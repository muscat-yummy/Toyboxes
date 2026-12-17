//! Bounded scalar evaluator for the example's already-validated IR.
//! Each reached IR instruction costs one fuel unit. This is not a timer.
use super::ir::{
    BinaryOp, CompareOp, IntType, MAX_ARGS, MAX_LABELS, MAX_LOCALS, MAX_OPS, MAX_STACK, Op,
    Program, UnaryOp, Value,
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Trap {
    DivideByZero,
    IntegerOverflow,
    Unreachable,
    InvalidArguments,
    Internal,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Slice {
    Yielded { used: u64 },
    Returned { used: u64, value: Value },
    Trapped { used: u64, reason: Trap },
}

#[derive(Clone, Copy)]
enum Terminal {
    Returned(Value),
    Trapped(Trap),
}

impl Terminal {
    fn report(self, used: u64) -> Slice {
        match self {
            Self::Returned(value) => Slice::Returned { used, value },
            Self::Trapped(reason) => Slice::Trapped { used, reason },
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    Block(Option<IntType>),
    Loop(Option<IntType>),
    If(Option<IntType>),
}

#[derive(Clone, Copy)]
struct Label {
    kind: Kind,
    floor: usize,
    body: usize,
    end: usize,
}

const EMPTY_VALUE: Value = Value::I32(0);
const EMPTY_LABEL: Label = Label {
    kind: Kind::Block(None),
    floor: 0,
    body: 0,
    end: 0,
};

pub(super) struct Vm<'p> {
    program: &'p Program,
    pc: usize,
    locals: [Value; MAX_LOCALS],
    stack: [Value; MAX_STACK],
    height: usize,
    labels: [Label; MAX_LABELS],
    depth: usize,
    terminal: Option<Terminal>,
}

impl<'p> Vm<'p> {
    pub(super) fn new(program: &'p Program, args: &[Value]) -> Result<Self, Trap> {
        let params = usize::from(program.param_count);
        if params > MAX_ARGS
            || program.locals.len() > MAX_LOCALS
            || params > program.locals.len()
            || !(1..=MAX_OPS).contains(&program.ops.len())
        {
            return Err(Trap::Internal);
        }
        if args.len() != params
            || args
                .iter()
                .zip(program.locals.iter())
                .any(|(&a, &t)| ty(a) != t)
        {
            return Err(Trap::InvalidArguments);
        }
        let mut locals = [EMPTY_VALUE; MAX_LOCALS];
        for (slot, &ty) in locals.iter_mut().zip(program.locals.iter()) {
            *slot = match ty {
                IntType::I32 => Value::I32(0),
                IntType::I64 => Value::I64(0),
            };
        }
        locals[..params].copy_from_slice(args);
        Ok(Self {
            program,
            pc: 0,
            locals,
            stack: [EMPTY_VALUE; MAX_STACK],
            height: 0,
            labels: [EMPTY_LABEL; MAX_LABELS],
            depth: 0,
            terminal: None,
        })
    }

    pub(super) fn advance(&mut self, fuel: u64) -> Slice {
        if let Some(result) = self.terminal {
            return result.report(0);
        }
        let mut used = 0;
        while used < fuel {
            let Some(&op) = self.program.ops.get(self.pc) else {
                return self.finish(Terminal::Trapped(Trap::Internal), used);
            };
            // Reserve before touching the program counter or VM state.
            used += 1;
            self.pc += 1;
            match self.step(op) {
                Ok(None) => {}
                Ok(Some(value)) => return self.finish(Terminal::Returned(value), used),
                Err(reason) => return self.finish(Terminal::Trapped(reason), used),
            }
        }
        Slice::Yielded { used }
    }

    fn finish(&mut self, terminal: Terminal, used: u64) -> Slice {
        self.terminal = Some(terminal);
        terminal.report(used)
    }

    fn step(&mut self, op: Op) -> Result<Option<Value>, Trap> {
        match op {
            Op::Nop => {}
            Op::Unreachable => return Err(Trap::Unreachable),
            Op::Const(value) => self.push(value)?,
            Op::LocalGet(index) => {
                let slot = self.local_index(index)?;
                self.push(self.locals[slot])?;
            }
            Op::LocalSet(index) | Op::LocalTee(index) => {
                let slot = self.local_index(index)?;
                let value = if matches!(op, Op::LocalSet(_)) {
                    self.pop()?
                } else {
                    self.peek()?
                };
                if ty(value) != self.program.locals[slot] {
                    return Err(Trap::Internal);
                }
                self.locals[slot] = value;
            }
            Op::Drop => {
                self.pop()?;
            }
            Op::Select => {
                let condition = self.i32()?;
                let if_zero = self.pop()?;
                let if_nonzero = self.pop()?;
                if ty(if_zero) != ty(if_nonzero) {
                    return Err(Trap::Internal);
                }
                self.push(if condition == 0 { if_zero } else { if_nonzero })?;
            }
            Op::Unary(int, op) => {
                let result = match int {
                    IntType::I32 => unary32(op, self.i32()?),
                    IntType::I64 => unary64(op, self.i64()?),
                };
                self.push(result)?;
            }
            Op::Binary(int, op) => {
                let result = match int {
                    IntType::I32 => {
                        let right = self.i32()?;
                        binary32(op, self.i32()?, right)?
                    }
                    IntType::I64 => {
                        let right = self.i64()?;
                        binary64(op, self.i64()?, right)?
                    }
                };
                self.push(result)?;
            }
            Op::Compare(int, op) => {
                let result = match int {
                    IntType::I32 => {
                        let right = self.i32()?;
                        compare32(op, self.i32()?, right)
                    }
                    IntType::I64 => {
                        let right = self.i64()?;
                        compare64(op, self.i64()?, right)
                    }
                };
                self.push(result)?;
            }
            Op::I32WrapI64 => {
                let value = self.i64()?;
                self.push(Value::I32(value as i32))?;
            }
            Op::I64ExtendI32S => {
                let value = self.i32()?;
                self.push(Value::I64(i64::from(value)))?;
            }
            Op::I64ExtendI32U => {
                let value = self.i32()?;
                self.push(Value::I64(i64::from(value as u32)))?;
            }
            Op::Block { end, result } => self.enter(Kind::Block(result), end)?,
            Op::Loop { end, result } => self.enter(Kind::Loop(result), end)?,
            Op::If {
                otherwise,
                end,
                result,
            } => {
                let condition = self.i32()?;
                let otherwise = usize::from(otherwise);
                if !(self.pc..=usize::from(end)).contains(&otherwise) {
                    return Err(Trap::Internal);
                }
                self.enter(Kind::If(result), end)?;
                if condition == 0 {
                    self.pc = otherwise;
                }
            }
            Op::Else { end } => {
                let label = self.active()?;
                if !matches!(label.kind, Kind::If(_))
                    || label.end != usize::from(end)
                    || !self.exit_values_match(label)
                {
                    return Err(Trap::Internal);
                }
                // Keep the frame until End. The false arm is not executed.
                self.pc = label.end;
            }
            Op::End => {
                let label = self.active()?;
                if label.end + 1 != self.pc || !self.exit_values_match(label) {
                    return Err(Trap::Internal);
                }
                self.depth -= 1;
            }
            Op::Br(depth) => self.branch(depth)?,
            Op::BrIf(depth) => {
                if self.i32()? != 0 {
                    self.branch(depth)?;
                }
            }
            Op::BrTable { depths, default } => {
                let selector = self.i32()? as u32;
                let depth = usize::try_from(selector)
                    .ok()
                    .and_then(|index| depths.get(index))
                    .copied()
                    .unwrap_or(default);
                let index = self
                    .depth
                    .checked_sub(usize::from(depth) + 1)
                    .ok_or(Trap::Internal)?;
                if self.labels.get(index).map(|label| label.kind) != Some(Kind::Block(None)) {
                    return Err(Trap::Internal);
                }
                self.branch(depth)?;
            }
            Op::Return | Op::Halt => {
                if matches!(op, Op::Halt) && (self.depth != 0 || self.height != 1) {
                    return Err(Trap::Internal);
                }
                let value = self.pop()?;
                if ty(value) != self.program.result {
                    return Err(Trap::Internal);
                }
                return Ok(Some(value));
            }
        }
        Ok(None)
    }

    fn local_index(&self, index: u8) -> Result<usize, Trap> {
        let index = usize::from(index);
        (index < self.program.locals.len())
            .then_some(index)
            .ok_or(Trap::Internal)
    }

    fn active(&self) -> Result<Label, Trap> {
        self.depth
            .checked_sub(1)
            .map(|i| self.labels[i])
            .ok_or(Trap::Internal)
    }

    fn enter(&mut self, kind: Kind, end: u16) -> Result<(), Trap> {
        let end = usize::from(end);
        if end < self.pc || !matches!(self.program.ops.get(end), Some(Op::End)) {
            return Err(Trap::Internal);
        }
        let room = self.labels.get_mut(self.depth).ok_or(Trap::Internal)?;
        *room = Label {
            kind,
            floor: self.height,
            body: self.pc,
            end,
        };
        self.depth += 1;
        Ok(())
    }

    fn exit_values_match(&self, label: Label) -> bool {
        match label.kind {
            Kind::If(Some(result)) | Kind::Block(Some(result)) | Kind::Loop(Some(result)) => {
                self.height.checked_sub(label.floor) == Some(1)
                    && self
                        .stack
                        .get(label.floor)
                        .is_some_and(|&v| ty(v) == result)
            }
            _ => self.height == label.floor,
        }
    }

    fn branch(&mut self, depth: u8) -> Result<(), Trap> {
        let index = self
            .depth
            .checked_sub(usize::from(depth) + 1)
            .ok_or(Trap::Internal)?;
        let label = self.labels[index];
        if matches!(label.kind, Kind::If(Some(_))) || self.height < label.floor {
            return Err(Trap::Internal);
        }
        // Check the live payload against the innermost floor before
        // dropping intermediate operands and labels.
        let result = if let Kind::Block(Some(result)) = label.kind {
            let value = self.peek()?;
            if ty(value) != result {
                return Err(Trap::Internal);
            }
            Some(value)
        } else {
            None
        };
        self.height = label.floor;
        if let Some(value) = result {
            self.push(value)?;
        }
        if matches!(label.kind, Kind::Loop(_)) {
            // A loop backedge has its parameter arity (zero), not its result arity.
            self.pc = label.body;
            self.depth = index + 1;
        } else {
            self.pc = label.end + 1;
            self.depth = index;
        }
        Ok(())
    }

    fn push(&mut self, value: Value) -> Result<(), Trap> {
        *self.stack.get_mut(self.height).ok_or(Trap::Internal)? = value;
        self.height += 1;
        Ok(())
    }

    fn peek(&self) -> Result<Value, Trap> {
        let floor = self.active().map_or(0, |label| label.floor);
        if self.height <= floor {
            return Err(Trap::Internal);
        }
        Ok(self.stack[self.height - 1])
    }

    fn pop(&mut self) -> Result<Value, Trap> {
        let value = self.peek()?;
        self.height -= 1;
        Ok(value)
    }

    fn i32(&mut self) -> Result<i32, Trap> {
        match self.pop()? {
            Value::I32(value) => Ok(value),
            Value::I64(_) => Err(Trap::Internal),
        }
    }

    fn i64(&mut self) -> Result<i64, Trap> {
        match self.pop()? {
            Value::I64(value) => Ok(value),
            Value::I32(_) => Err(Trap::Internal),
        }
    }
}

fn ty(value: Value) -> IntType {
    match value {
        Value::I32(_) => IntType::I32,
        Value::I64(_) => IntType::I64,
    }
}

macro_rules! integer_ops {
    ($int:ty, $uint:ty, $value:ident, $unary:ident, $bin:ident, $cmp:ident) => {
        fn $unary(op: UnaryOp, value: $int) -> Value {
            match op {
                UnaryOp::Eqz => Value::I32(i32::from(value == 0)),
                UnaryOp::Clz => Value::$value(value.leading_zeros() as $int),
                UnaryOp::Ctz => Value::$value(value.trailing_zeros() as $int),
                UnaryOp::Popcnt => Value::$value(value.count_ones() as $int),
            }
        }

        fn $bin(op: BinaryOp, left: $int, right: $int) -> Result<Value, Trap> {
            use BinaryOp::*;
            let value = match op {
                DivS | DivU | RemS | RemU if right == 0 => return Err(Trap::DivideByZero),
                Add => left.wrapping_add(right),
                Sub => left.wrapping_sub(right),
                Mul => left.wrapping_mul(right),
                DivS => left.checked_div(right).ok_or(Trap::IntegerOverflow)?,
                DivU => ((left as $uint) / (right as $uint)) as $int,
                RemS => left.wrapping_rem(right),
                RemU => ((left as $uint) % (right as $uint)) as $int,
                And => left & right,
                Or => left | right,
                Xor => left ^ right,
                Shl => left.wrapping_shl(right as u32),
                ShrS => left.wrapping_shr(right as u32),
                ShrU => (left as $uint).wrapping_shr(right as u32) as $int,
                RotL => left.rotate_left(right as u32),
                RotR => left.rotate_right(right as u32),
            };
            Ok(Value::$value(value))
        }

        fn $cmp(op: CompareOp, left: $int, right: $int) -> Value {
            use CompareOp::*;
            let result = match op {
                Eq => left == right,
                Ne => left != right,
                LtS => left < right,
                LtU => (left as $uint) < (right as $uint),
                LeS => left <= right,
                LeU => (left as $uint) <= (right as $uint),
                GtS => left > right,
                GtU => (left as $uint) > (right as $uint),
                GeS => left >= right,
                GeU => (left as $uint) >= (right as $uint),
            };
            Value::I32(i32::from(result))
        }
    };
}

integer_ops!(i32, u32, I32, unary32, binary32, compare32);
integer_ops!(i64, u64, I64, unary64, binary64, compare64);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zero_fuel_does_nothing_and_terminals_are_sticky() {
        let program = Program {
            param_count: 0,
            locals: Box::new([]),
            result: IntType::I32,
            ops: Box::new([
                Op::Const(Value::I32(i32::MAX)),
                Op::Const(Value::I32(1)),
                Op::Binary(IntType::I32, BinaryOp::Add),
                Op::Halt,
            ]),
        };
        let mut vm = Vm::new(&program, &[]).unwrap();
        assert_eq!(vm.advance(0), Slice::Yielded { used: 0 });
        assert_eq!(vm.pc, 0);
        assert_eq!(vm.height, 0);
        assert_eq!(vm.advance(3), Slice::Yielded { used: 3 });
        assert_eq!(
            vm.advance(1),
            Slice::Returned {
                used: 1,
                value: Value::I32(i32::MIN)
            },
        );
        assert_eq!(
            vm.advance(9),
            Slice::Returned {
                used: 0,
                value: Value::I32(i32::MIN)
            },
        );
    }

    #[test]
    fn integer_edges_follow_wasm_rules() {
        assert_eq!(
            binary64(BinaryOp::DivS, i64::MIN, -1),
            Err(Trap::IntegerOverflow),
        );
        assert_eq!(binary64(BinaryOp::RemS, i64::MIN, -1), Ok(Value::I64(0)),);
        assert_eq!(binary32(BinaryOp::DivU, -1, 0), Err(Trap::DivideByZero));
        assert_eq!(binary32(BinaryOp::ShrS, -8, 33), Ok(Value::I32(-4)));
        assert_eq!(
            binary64(BinaryOp::ShrU, -8, 65),
            Ok(Value::I64(i64::MAX - 3))
        );
        assert_eq!(unary64(UnaryOp::Eqz, 0), Value::I32(1));
    }

    #[test]
    fn exits_all_nested_labels_without_discarding_the_outer_operand() {
        let program = Program {
            param_count: 0,
            locals: Box::new([]),
            result: IntType::I32,
            ops: Box::new([
                Op::Const(Value::I32(7)),
                Op::Block {
                    end: 7,
                    result: None,
                },
                Op::Loop {
                    end: 6,
                    result: None,
                },
                Op::Const(Value::I32(12)),
                Op::Br(1),
                Op::Unreachable,
                Op::End,
                Op::End,
                Op::Halt,
            ]),
        };
        let mut vm = Vm::new(&program, &[]).unwrap();
        assert_eq!(vm.advance(5), Slice::Yielded { used: 5 });
        assert_eq!(vm.depth, 0);
        assert_eq!(vm.height, 1);
        assert_eq!(
            vm.advance(1),
            Slice::Returned {
                used: 1,
                value: Value::I32(7)
            }
        );
    }

    #[test]
    fn if_arms_do_not_execute_each_others_instructions() {
        let program = Program {
            param_count: 1,
            locals: Box::new([IntType::I32]),
            result: IntType::I32,
            ops: Box::new([
                Op::LocalGet(0),
                Op::If {
                    otherwise: 4,
                    end: 5,
                    result: None,
                },
                Op::Nop,
                Op::Else { end: 5 },
                Op::Unreachable,
                Op::End,
                Op::Const(Value::I32(3)),
                Op::Halt,
            ]),
        };
        let mut yes = Vm::new(&program, &[Value::I32(1)]).unwrap();
        let mut no = Vm::new(&program, &[Value::I32(0)]).unwrap();
        assert_eq!(
            yes.advance(100),
            Slice::Returned {
                used: 7,
                value: Value::I32(3)
            }
        );
        assert_eq!(
            no.advance(100),
            Slice::Trapped {
                used: 3,
                reason: Trap::Unreachable
            }
        );
        assert_eq!(
            no.advance(0),
            Slice::Trapped {
                used: 0,
                reason: Trap::Unreachable
            }
        );
    }
}
