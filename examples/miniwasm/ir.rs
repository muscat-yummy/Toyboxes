//! Private, closed intermediate representation for the research example only.
//! A Program is produced by the bounded decoder after WebAssembly validation.

pub(super) const MAX_MODULE_BYTES: usize = 16 * 1024;
pub(super) const MAX_OPS: usize = 1_024;
pub(super) const MAX_ARGS: usize = 4;
pub(super) const MAX_LOCALS: usize = 16;
pub(super) const MAX_STACK: usize = 128;
pub(super) const MAX_LABELS: usize = 16;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum IntType {
    I32,
    I64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Value {
    I32(i32),
    I64(i64),
}

#[derive(Clone, Copy, Debug)]
pub(super) enum UnaryOp {
    Eqz,
    Clz,
    Ctz,
    Popcnt,
}

#[derive(Clone, Copy, Debug)]
pub(super) enum BinaryOp {
    Add,
    Sub,
    Mul,
    DivS,
    DivU,
    RemS,
    RemU,
    And,
    Or,
    Xor,
    Shl,
    ShrS,
    ShrU,
    RotL,
    RotR,
}

#[derive(Clone, Copy, Debug)]
pub(super) enum CompareOp {
    Eq,
    Ne,
    LtS,
    LtU,
    LeS,
    LeU,
    GtS,
    GtU,
    GeS,
    GeU,
}

#[derive(Clone, Copy, Debug)]
pub(super) enum Op {
    Nop,
    Unreachable,
    Const(Value),
    LocalGet(u8),
    LocalSet(u8),
    LocalTee(u8),
    Drop,
    Select,
    Unary(IntType, UnaryOp),
    Binary(IntType, BinaryOp),
    Compare(IntType, CompareOp),
    I32WrapI64,
    I64ExtendI32S,
    I64ExtendI32U,
    Block {
        end: u16,
        result: Option<IntType>,
    },
    Loop {
        end: u16,
        result: Option<IntType>,
    },
    // otherwise = next instruction after Else; without Else = matching End.
    If {
        otherwise: u16,
        end: u16,
        result: Option<IntType>,
    },
    Else {
        end: u16,
    },
    End,
    Br(u8),
    BrIf(u8),
    BrTable {
        depths: [u8; 4],
        default: u8,
    },
    Return,
    Halt,
}

#[derive(Debug)]
pub(super) struct Program {
    pub(super) param_count: u8,
    /// All locals, including function parameters first.
    pub(super) locals: Box<[IntType]>,
    pub(super) result: IntType,
    pub(super) ops: Box<[Op]>,
}
