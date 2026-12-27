const std = @import("std");

pub const Span = struct { start: u64, end: u64 };

pub fn unionNs(spans: []Span, run: Span) error{InvalidSpan}!u64 {
    if (run.end < run.start) return error.InvalidSpan;
    for (spans) |s| {
        if (s.start < run.start or s.end > run.end or s.end < s.start)
            return error.InvalidSpan;
    }
    std.mem.sort(Span, spans, {}, struct {
        fn less(_: void, a: Span, b: Span) bool {
            return a.start < b.start;
        }
    }.less);
    var end = run.start;
    var total: u64 = 0;
    for (spans) |s| {
        if (s.end <= end) continue;
        total += s.end - @max(end, s.start);
        end = s.end;
    }
    return total;
}

test "overlapping spans are counted once" {
    var spans = [_]Span{ .{ .start = 20, .end = 40 }, .{ .start = 10, .end = 30 }, .{ .start = 50, .end = 60 } };
    try std.testing.expectEqual(@as(u64, 40), try unionNs(&spans, .{ .start = 0, .end = 100 }));
}

test "out of bounds evidence is rejected" {
    var spans = [_]Span{.{ .start = 0, .end = 101 }};
    try std.testing.expectError(error.InvalidSpan, unionNs(&spans, .{ .start = 0, .end = 100 }));
}

test "empty evidence has zero coverage, not proof of zero overhead" {
    var spans = [_]Span{};
    try std.testing.expectEqual(@as(u64, 0), try unionNs(&spans, .{ .start = 0, .end = 100 }));
}
