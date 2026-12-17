use serde::Serialize;
use std::io::{self, Write};
use toyboxes::{Error, Limits, Result, Stats};

#[derive(Serialize)]
pub(super) struct StatsDetails {
    schema_version: u8,
    capacity: Limits,
    used: Limits,
    remaining: Limits,
    running: usize,
    active_slot_limit: usize,
    remaining_active_slots: usize,
}

impl StatsDetails {
    pub(super) fn from_stats(stats: Stats) -> Result<Self> {
        let Stats {
            capacity,
            used,
            running,
        } = stats;
        let invalid = || Error::new("E_STATE", "invalid pool reservation snapshot");
        // Managed stats validates every active reservation through Pool::reserve.
        // Derive the new display only from that returned snapshot.
        Ok(Self {
            schema_version: 1,
            capacity,
            used,
            remaining: Limits {
                memory: capacity
                    .memory
                    .checked_sub(used.memory)
                    .ok_or_else(invalid)?,
                storage: capacity
                    .storage
                    .checked_sub(used.storage)
                    .ok_or_else(invalid)?,
                cpu: capacity.cpu.checked_sub(used.cpu).ok_or_else(invalid)?,
            },
            running,
            active_slot_limit: Stats::MAX_RUNNING,
            remaining_active_slots: Stats::MAX_RUNNING
                .checked_sub(running)
                .ok_or_else(invalid)?,
        })
    }

    pub(super) fn print(&self, out: &mut impl Write) -> io::Result<()> {
        let (used, cap, remaining) = (&self.used, &self.capacity, &self.remaining);
        writeln!(
            out,
            "Active reservations: {}/{} ({} active slots remaining)\n\
             Memory: {}/{} B ({} B remaining)\n\
             Storage: {}/{} B ({} B remaining)\n\
             CPU: {}/{} millicores ({} millicores remaining)",
            self.running,
            self.active_slot_limit,
            self.remaining_active_slots,
            used.memory,
            cap.memory,
            remaining.memory,
            used.storage,
            cap.storage,
            remaining.storage,
            used.cpu,
            cap.cpu,
            remaining.cpu,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exactly_full_snapshot_has_no_headroom_or_active_slots() {
        let capacity = Limits::pool_default();
        let full = StatsDetails::from_stats(Stats {
            capacity,
            used: capacity,
            running: Stats::MAX_RUNNING,
        })
        .unwrap();
        assert_eq!(full.remaining.memory, 0);
        assert_eq!(full.remaining.storage, 0);
        assert_eq!(full.remaining.cpu, 0);
        assert_eq!(full.remaining_active_slots, 0);
    }
}
