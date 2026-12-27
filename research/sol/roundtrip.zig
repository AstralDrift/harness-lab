const std = @import("std");

pub const Turn = struct { received: u64, sent: u64 };
pub const Trace = struct {
    start: u64,
    end: u64,
    turns: []const Turn,
    expected_reads: usize,
    exit_ok: bool,
    transcript_ok: bool,
};
pub const Summary = struct {
    startup: u64,
    endpoint: u64,
    roundtrips: u64,
    finish: u64,
    total: u64,
};

pub fn summarize(t: Trace) error{InvalidTrace}!Summary {
    if (!t.exit_ok or !t.transcript_ok or t.end < t.start or
        t.turns.len == 0 or t.turns.len - 1 != t.expected_reads)
        return error.InvalidTrace;
    var previous = t.start;
    var endpoint: u64 = 0;
    var roundtrips: u64 = 0;
    for (t.turns, 0..) |turn, i| {
        if (turn.received < previous or turn.sent < turn.received or turn.sent > t.end)
            return error.InvalidTrace;
        if (i != 0) roundtrips += turn.received - previous;
        endpoint += turn.sent - turn.received;
        previous = turn.sent;
    }
    return .{
        .startup = t.turns[0].received - t.start,
        .endpoint = endpoint,
        .roundtrips = roundtrips,
        .finish = t.end - previous,
        .total = t.end - t.start,
    };
}

test "partition includes every nanosecond" {
    const turns = [_]Turn{ .{ .received = 20, .sent = 30 }, .{ .received = 70, .sent = 80 } };
    const s = try summarize(.{ .start = 10, .end = 100, .turns = &turns, .expected_reads = 1, .exit_ok = true, .transcript_ok = true });
    try std.testing.expectEqual(@as(u64, 40), s.roundtrips);
    try std.testing.expectEqual(s.total, s.startup + s.endpoint + s.roundtrips + s.finish);
}

test "missing request cannot be a success" {
    const turns = [_]Turn{.{ .received = 20, .sent = 30 }};
    try std.testing.expectError(error.InvalidTrace, summarize(.{ .start = 10, .end = 100, .turns = &turns, .expected_reads = 1, .exit_ok = true, .transcript_ok = true }));
}

test "overlapping endpoint boundaries rejected" {
    const turns = [_]Turn{ .{ .received = 20, .sent = 50 }, .{ .received = 40, .sent = 80 } };
    try std.testing.expectError(error.InvalidTrace, summarize(.{ .start = 10, .end = 100, .turns = &turns, .expected_reads = 1, .exit_ok = true, .transcript_ok = true }));
}

test "incorrect transcript cannot be a success" {
    const turns = [_]Turn{.{ .received = 20, .sent = 30 }};
    try std.testing.expectError(error.InvalidTrace, summarize(.{ .start = 10, .end = 100, .turns = &turns, .expected_reads = 0, .exit_ok = true, .transcript_ok = false }));
}
