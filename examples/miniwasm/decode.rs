//! Bounded structural screening, followed by upstream WebAssembly validation.
use super::ir::{
    BinaryOp, CompareOp, IntType, MAX_ARGS, MAX_LABELS, MAX_LOCALS, MAX_MODULE_BYTES, MAX_OPS,
    MAX_STACK, Op, Program, UnaryOp, Value,
};
use std::fmt;
use wasmparser::{
    BinaryReader, BlockType, Encoding, ExternalKind, FunctionBody, Operator, Parser, Payload,
    TypeSectionReader, ValType, ValidPayload, Validator, WasmFeatures,
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum DecodeError {
    Limit,
    Unsupported,
    Invalid,
}

impl fmt::Display for DecodeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Limit => "miniwasm module exceeds a decoder limit",
            Self::Unsupported => "miniwasm does not support this module shape or operation",
            Self::Invalid => "invalid WebAssembly module",
        })
    }
}

impl std::error::Error for DecodeError {}

type Result<T> = std::result::Result<T, DecodeError>;

fn malformed(_: wasmparser::BinaryReaderError) -> DecodeError {
    DecodeError::Invalid
}

fn int_type(ty: ValType) -> Result<IntType> {
    match ty {
        ValType::I32 => Ok(IntType::I32),
        ValType::I64 => Ok(IntType::I64),
        _ => Err(DecodeError::Unsupported),
    }
}

struct Signature {
    param_count: u8,
    locals: Vec<IntType>,
    result: IntType,
}

fn signature(section: TypeSectionReader<'_>, module: &[u8]) -> Result<Signature> {
    if section.count() != 1 {
        return Err(DecodeError::Unsupported);
    }
    // This profile only accepts a plain function type. Check its marker
    // before using readers that can materialize recursive type groups.
    let offset = section.original_position();
    let bytes = module
        .get(offset..section.range().end)
        .ok_or(DecodeError::Invalid)?;
    let mut reader = BinaryReader::new(bytes, offset);
    if reader.read_u8().map_err(malformed)? != 0x60 {
        return Err(DecodeError::Unsupported);
    }
    let count = reader.read_var_u32().map_err(malformed)?;
    if count > MAX_ARGS as u32 {
        return Err(DecodeError::Limit);
    }
    let mut locals = Vec::new();
    locals
        .try_reserve_exact(MAX_LOCALS)
        .map_err(|_| DecodeError::Limit)?;
    for _ in 0..count {
        locals.push(int_type(reader.read().map_err(malformed)?)?);
    }
    if reader.read_var_u32().map_err(malformed)? != 1 {
        return Err(DecodeError::Unsupported);
    }
    let result = int_type(reader.read().map_err(malformed)?)?;
    if !reader.eof() {
        return Err(DecodeError::Invalid);
    }
    Ok(Signature {
        param_count: count as u8,
        locals,
        result,
    })
}

#[derive(Clone, Copy)]
struct Label {
    opener: usize,
    else_op: Option<usize>,
}

fn lower_body(body: FunctionBody<'_>, sig: &mut Signature) -> Result<Vec<Op>> {
    let declarations = body.get_locals_reader().map_err(malformed)?;
    if declarations.get_count() > MAX_LOCALS as u32 {
        return Err(DecodeError::Limit);
    }
    for declaration in declarations {
        let (count, ty) = declaration.map_err(malformed)?;
        let ty = int_type(ty)?;
        let capacity = (MAX_LOCALS - sig.locals.len()) as u32;
        if count > capacity {
            return Err(DecodeError::Limit);
        }
        sig.locals.resize(sig.locals.len() + count as usize, ty);
    }

    let mut ops = Vec::new();
    // Every Wasm operator consumes at least one byte; locals are also
    // included in the body size, so this is an upper bound without growth.
    ops.try_reserve_exact(body.as_bytes().len().min(MAX_OPS))
        .map_err(|_| DecodeError::Limit)?;
    let mut labels = [Label {
        opener: 0,
        else_op: None,
    }; MAX_LABELS];
    let mut depth = 0;
    let mut reader = body.get_operators_reader().map_err(malformed)?;
    let mut finished = false;
    while !reader.eof() {
        if finished {
            return Err(DecodeError::Invalid);
        }
        if ops.len() == MAX_OPS {
            return Err(DecodeError::Limit);
        }
        let pc = ops.len();
        let op = match reader.read().map_err(malformed)? {
            Operator::Loop { blockty } if blockty != BlockType::Empty => {
                return Err(DecodeError::Unsupported);
            }
            opening @ (Operator::Block { .. } | Operator::Loop { .. } | Operator::If { .. }) => {
                let label = labels.get_mut(depth).ok_or(DecodeError::Limit)?;
                *label = Label {
                    opener: pc,
                    else_op: None,
                };
                depth += 1;
                match opening {
                    Operator::Block { blockty } => Op::Block {
                        end: 0,
                        result: scalar_result(blockty)?,
                    },
                    Operator::Loop { .. } => Op::Loop { end: 0 },
                    Operator::If { blockty } => Op::If {
                        otherwise: 0,
                        end: 0,
                        result: scalar_result(blockty)?,
                    },
                    _ => return Err(DecodeError::Invalid),
                }
            }
            Operator::Else => {
                let idx = depth.checked_sub(1).ok_or(DecodeError::Invalid)?;
                let label = &mut labels[idx];
                if label.else_op.is_some() || !matches!(ops.get(label.opener), Some(Op::If { .. }))
                {
                    return Err(DecodeError::Invalid);
                }
                label.else_op = Some(pc);
                Op::Else { end: 0 }
            }
            Operator::End if depth == 0 => {
                finished = true;
                Op::Halt
            }
            Operator::End => {
                depth -= 1;
                patch_end(&mut ops, labels[depth], pc)?;
                Op::End
            }
            Operator::BrTable { targets } => {
                if targets.len() > 4 {
                    return Err(DecodeError::Unsupported);
                }
                let checked_depth = |relative| table_depth(&ops, &labels[..depth], relative);
                let default = checked_depth(targets.default())?;
                // Padding with the default keeps all unused slots equivalent.
                let mut depths = [default; 4];
                for (slot, relative) in depths.iter_mut().zip(targets.targets()) {
                    *slot = checked_depth(relative.map_err(malformed)?)?;
                }
                Op::BrTable { depths, default }
            }
            ref branch @ (Operator::Br { relative_depth } | Operator::BrIf { relative_depth }) => {
                if relative_depth > depth as u32 {
                    return Err(DecodeError::Invalid);
                }
                if relative_depth == depth as u32 {
                    // This intentionally excludes the implicit function label;
                    // use the explicit return opcode instead.
                    return Err(DecodeError::Unsupported);
                }
                let target = labels[depth - 1 - relative_depth as usize];
                if matches!(
                    ops.get(target.opener),
                    Some(Op::If {
                        result: Some(_),
                        ..
                    })
                ) {
                    return Err(DecodeError::Unsupported);
                }
                if matches!(branch, Operator::Br { .. }) {
                    Op::Br(relative_depth as u8)
                } else {
                    Op::BrIf(relative_depth as u8)
                }
            }
            other => leaf(other, sig.locals.len())?,
        };
        ops.push(op);
    }
    if !finished {
        return Err(DecodeError::Invalid);
    }
    Ok(ops)
}

fn table_depth(ops: &[Op], labels: &[Label], relative: u32) -> Result<u8> {
    if relative > labels.len() as u32 {
        return Err(DecodeError::Invalid);
    }
    if relative == labels.len() as u32 {
        return Err(DecodeError::Unsupported);
    }
    let target = labels[labels.len() - 1 - relative as usize];
    if !matches!(ops.get(target.opener), Some(Op::Block { result: None, .. })) {
        return Err(DecodeError::Unsupported);
    }
    Ok(relative as u8)
}

fn scalar_result(blockty: BlockType) -> Result<Option<IntType>> {
    match blockty {
        BlockType::Empty => Ok(None),
        BlockType::Type(value) => Ok(Some(int_type(value)?)),
        BlockType::FuncType(_) => Err(DecodeError::Unsupported),
    }
}

fn patch_end(ops: &mut [Op], label: Label, pc: usize) -> Result<()> {
    let end = u16::try_from(pc).map_err(|_| DecodeError::Limit)?;
    // Op count is screened before assigning any program counters.
    let otherwise = match label.else_op {
        Some(i) => {
            let Some(Op::Else { end: dest }) = ops.get_mut(i) else {
                return Err(DecodeError::Invalid);
            };
            *dest = end;
            u16::try_from(i.checked_add(1).ok_or(DecodeError::Limit)?)
                .map_err(|_| DecodeError::Limit)?
        }
        None => end,
    };
    match ops.get_mut(label.opener) {
        Some(Op::Block { end: dest, .. } | Op::Loop { end: dest }) => *dest = end,
        Some(Op::If {
            end: dest,
            otherwise: alternate,
            result,
        }) => {
            if result.is_some() && label.else_op.is_none() {
                return Err(DecodeError::Invalid);
            }
            *dest = end;
            *alternate = otherwise;
        }
        _ => return Err(DecodeError::Invalid),
    }
    Ok(())
}

fn local(index: u32, count: usize) -> Result<u8> {
    if index >= count as u32 {
        Err(DecodeError::Invalid)
    } else {
        u8::try_from(index).map_err(|_| DecodeError::Limit)
    }
}

fn leaf(operator: Operator<'_>, locals: usize) -> Result<Op> {
    use Operator::*;
    Ok(match operator {
        Nop => Op::Nop,
        Unreachable => Op::Unreachable,
        I32Const { value } => Op::Const(Value::I32(value)),
        I64Const { value } => Op::Const(Value::I64(value)),
        LocalGet { local_index } => Op::LocalGet(local(local_index, locals)?),
        LocalSet { local_index } => Op::LocalSet(local(local_index, locals)?),
        LocalTee { local_index } => Op::LocalTee(local(local_index, locals)?),
        Drop => Op::Drop,
        Select => Op::Select,
        Return => Op::Return,
        I32WrapI64 => Op::I32WrapI64,
        I64ExtendI32S => Op::I64ExtendI32S,
        I64ExtendI32U => Op::I64ExtendI32U,
        I32Eqz => Op::Unary(IntType::I32, UnaryOp::Eqz),
        I32Clz => Op::Unary(IntType::I32, UnaryOp::Clz),
        I32Ctz => Op::Unary(IntType::I32, UnaryOp::Ctz),
        I32Popcnt => Op::Unary(IntType::I32, UnaryOp::Popcnt),
        I64Eqz => Op::Unary(IntType::I64, UnaryOp::Eqz),
        I64Clz => Op::Unary(IntType::I64, UnaryOp::Clz),
        I64Ctz => Op::Unary(IntType::I64, UnaryOp::Ctz),
        I64Popcnt => Op::Unary(IntType::I64, UnaryOp::Popcnt),
        I32Add => Op::Binary(IntType::I32, BinaryOp::Add),
        I32Sub => Op::Binary(IntType::I32, BinaryOp::Sub),
        I32Mul => Op::Binary(IntType::I32, BinaryOp::Mul),
        I32DivS => Op::Binary(IntType::I32, BinaryOp::DivS),
        I32DivU => Op::Binary(IntType::I32, BinaryOp::DivU),
        I32RemS => Op::Binary(IntType::I32, BinaryOp::RemS),
        I32RemU => Op::Binary(IntType::I32, BinaryOp::RemU),
        I32And => Op::Binary(IntType::I32, BinaryOp::And),
        I32Or => Op::Binary(IntType::I32, BinaryOp::Or),
        I32Xor => Op::Binary(IntType::I32, BinaryOp::Xor),
        I32Shl => Op::Binary(IntType::I32, BinaryOp::Shl),
        I32ShrS => Op::Binary(IntType::I32, BinaryOp::ShrS),
        I32ShrU => Op::Binary(IntType::I32, BinaryOp::ShrU),
        I32Rotl => Op::Binary(IntType::I32, BinaryOp::RotL),
        I32Rotr => Op::Binary(IntType::I32, BinaryOp::RotR),
        I64Add => Op::Binary(IntType::I64, BinaryOp::Add),
        I64Sub => Op::Binary(IntType::I64, BinaryOp::Sub),
        I64Mul => Op::Binary(IntType::I64, BinaryOp::Mul),
        I64DivS => Op::Binary(IntType::I64, BinaryOp::DivS),
        I64DivU => Op::Binary(IntType::I64, BinaryOp::DivU),
        I64RemS => Op::Binary(IntType::I64, BinaryOp::RemS),
        I64RemU => Op::Binary(IntType::I64, BinaryOp::RemU),
        I64And => Op::Binary(IntType::I64, BinaryOp::And),
        I64Or => Op::Binary(IntType::I64, BinaryOp::Or),
        I64Xor => Op::Binary(IntType::I64, BinaryOp::Xor),
        I64Shl => Op::Binary(IntType::I64, BinaryOp::Shl),
        I64ShrS => Op::Binary(IntType::I64, BinaryOp::ShrS),
        I64ShrU => Op::Binary(IntType::I64, BinaryOp::ShrU),
        I64Rotl => Op::Binary(IntType::I64, BinaryOp::RotL),
        I64Rotr => Op::Binary(IntType::I64, BinaryOp::RotR),
        I32Eq => Op::Compare(IntType::I32, CompareOp::Eq),
        I32Ne => Op::Compare(IntType::I32, CompareOp::Ne),
        I32LtS => Op::Compare(IntType::I32, CompareOp::LtS),
        I32LtU => Op::Compare(IntType::I32, CompareOp::LtU),
        I32LeS => Op::Compare(IntType::I32, CompareOp::LeS),
        I32LeU => Op::Compare(IntType::I32, CompareOp::LeU),
        I32GtS => Op::Compare(IntType::I32, CompareOp::GtS),
        I32GtU => Op::Compare(IntType::I32, CompareOp::GtU),
        I32GeS => Op::Compare(IntType::I32, CompareOp::GeS),
        I32GeU => Op::Compare(IntType::I32, CompareOp::GeU),
        I64Eq => Op::Compare(IntType::I64, CompareOp::Eq),
        I64Ne => Op::Compare(IntType::I64, CompareOp::Ne),
        I64LtS => Op::Compare(IntType::I64, CompareOp::LtS),
        I64LtU => Op::Compare(IntType::I64, CompareOp::LtU),
        I64LeS => Op::Compare(IntType::I64, CompareOp::LeS),
        I64LeU => Op::Compare(IntType::I64, CompareOp::LeU),
        I64GtS => Op::Compare(IntType::I64, CompareOp::GtS),
        I64GtU => Op::Compare(IntType::I64, CompareOp::GtU),
        I64GeS => Op::Compare(IntType::I64, CompareOp::GeS),
        I64GeU => Op::Compare(IntType::I64, CompareOp::GeU),
        _ => return Err(DecodeError::Unsupported),
    })
}

fn validate(module: &[u8]) -> Result<()> {
    // Validation is deliberately deferred until the bounded shape and
    // operator whitelist have already been checked, including dead code.
    let mut validator = Validator::new_with_features(WasmFeatures::empty());
    let mut found = false;
    let mut ended = false;
    for payload in Parser::new(0).parse_all(module) {
        let payload = payload.map_err(malformed)?;
        match validator.payload(&payload).map_err(malformed)? {
            ValidPayload::Func(func, body) if !found => {
                found = true;
                let mut func = func.into_validator(Default::default());
                let mut reader = body.get_binary_reader();
                func.read_locals(&mut reader).map_err(malformed)?;
                while !reader.eof() {
                    let offset = reader.original_position();
                    let operator = reader.read_operator().map_err(malformed)?;
                    func.op(offset, &operator).map_err(malformed)?;
                    if func.operand_stack_height() > MAX_STACK as u32 {
                        return Err(DecodeError::Limit);
                    }
                }
                func.finish(reader.original_position()).map_err(malformed)?;
            }
            ValidPayload::End(_) => ended = true,
            ValidPayload::Ok => {}
            _ => return Err(DecodeError::Invalid),
        }
    }
    if found && ended {
        Ok(())
    } else {
        Err(DecodeError::Invalid)
    }
}

/// Decode only the closed numeric subset. No input can select host capabilities.
pub(super) fn decode(module: &[u8]) -> Result<Program> {
    if module.len() > MAX_MODULE_BYTES {
        return Err(DecodeError::Limit);
    }
    let mut sig = None;
    let mut ops = None;
    let mut ended = false;
    for (index, payload) in Parser::new(0).parse_all(module).enumerate() {
        use Payload::*;
        match (index, payload.map_err(malformed)?) {
            (
                0,
                Version {
                    num: 1,
                    encoding: Encoding::Module,
                    ..
                },
            ) => {}
            (1, TypeSection(section)) => sig = Some(signature(section, module)?),
            (2, FunctionSection(section)) if section.count() == 1 => {
                let index = section
                    .into_iter()
                    .next()
                    .ok_or(DecodeError::Invalid)?
                    .map_err(malformed)?;
                if index != 0 {
                    return Err(DecodeError::Invalid);
                }
            }
            (3, ExportSection(section)) if section.count() == 1 => {
                let export = section
                    .into_iter()
                    .next()
                    .ok_or(DecodeError::Invalid)?
                    .map_err(malformed)?;
                if export.kind != ExternalKind::Func || export.name != "run" {
                    return Err(DecodeError::Unsupported);
                }
                if export.index != 0 {
                    return Err(DecodeError::Invalid);
                }
            }
            (4, CodeSectionStart { count: 1, .. }) => {}
            (5, CodeSectionEntry(body)) => {
                let sig = sig.as_mut().ok_or(DecodeError::Invalid)?;
                ops = Some(lower_body(body, sig)?);
            }
            (6, End(_)) => ended = true,
            _ => return Err(DecodeError::Unsupported),
        }
    }
    if !ended {
        return Err(DecodeError::Invalid);
    }
    validate(module)?;
    let sig = sig.ok_or(DecodeError::Invalid)?;
    let ops = ops.ok_or(DecodeError::Invalid)?;
    Ok(Program {
        param_count: sig.param_count,
        locals: sig.locals.into_boxed_slice(),
        result: sig.result,
        ops: ops.into_boxed_slice(),
    })
}
