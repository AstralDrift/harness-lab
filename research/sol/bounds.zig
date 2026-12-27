const std = @import("std");

pub const Verdict = enum { pass, fail, unresolved };
pub const Bounds = struct {
    lower_ns: u64,
    upper_ns: u64,
    total_ns: u64,

    pub fn verdict(self: Bounds) Verdict {
        const budget = self.total_ns / 10000;
        if (self.upper_ns <= budget) return .pass;
        if (self.lower_ns > budget) return .fail;
        return .unresolved;
    }
};

pub fn bounds(total: u64, measured: u64, unknown: u64) error{InvalidAccounting}!Bounds {
    if (total == 0 or measured > total or unknown > total - measured)
        return error.InvalidAccounting;
    return .{ .lower_ns = measured, .upper_ns = measured + unknown, .total_ns = total };
}

test "exact threshold passes" {
    const b = try bounds(10_000_000_000, 1_000_000, 0);
    try std.testing.expectEqual(Verdict.pass, b.verdict());
}

test "uncertainty straddles target" {
    const b = try bounds(10_000_000_000, 700_000, 600_000);
    try std.testing.expectEqual(Verdict.unresolved, b.verdict());
}

test "one nanosecond beyond budget fails" {
    const b = try bounds(10_000_000_000, 1_000_001, 0);
    try std.testing.expectEqual(Verdict.fail, b.verdict());
}

test "invalid and missing duration rejected" {
    try std.testing.expectError(error.InvalidAccounting, bounds(0, 0, 0));
    try std.testing.expectError(error.InvalidAccounting, bounds(100, 80, 21));
}

test "all unknown cannot establish target" {
    const b = try bounds(100, 0, 100);
    try std.testing.expectEqual(Verdict.unresolved, b.verdict());
}
