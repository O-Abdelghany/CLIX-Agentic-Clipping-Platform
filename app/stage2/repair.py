"""Stage 2 edge repair: join a moment that a segment boundary cut in two.

Pass 2 workers mark a moment that touches their segment's edge with cut_at_end /
cut_at_start instead of guessing what they cannot see. For each pair of neighbouring
segments with such marks, one extra Pass 2 call reads the joined sentences; the new
moment that crosses the boundary replaces the two halves. If only one side marked the
cut, the call reads the flagged moment plus the whole neighbouring segment.
"""

from app.schemas.stage2 import StageError


def repair_edges(ctx, segments, drafts) -> list[StageError]:
    errors: list[StageError] = []
    pos = ctx.pos
    for i in range(len(segments) - 1):
        a, b = drafts[i], drafts[i + 1]
        if a.ad or b.ad:
            continue
        ends = [m for m in a.moments if m.cut_at_end]
        starts = [m for m in b.moments if m.cut_at_start]
        if not ends and not starts:
            continue
        left = max(ends, key=lambda m: pos[m.end_id]) if ends else None
        right = min(starts, key=lambda m: pos[m.start_id]) if starts else None
        start_id = left.start_id if left else segments[i].start_id
        end_id = right.end_id if right else segments[i + 1].end_id
        label = f"{segments[i].id}+{segments[i + 1].id}"
        out, errs = ctx.describe(label, f"{segments[i].title} / {segments[i + 1].title}",
                                 start_id, end_id)
        errors.extend(errs)
        cut = pos[segments[i + 1].start_id]
        joined = [m for m in (out.moments if out else [])
                  if pos[m.start_id] < cut <= pos[m.end_id]]
        if not joined:
            errors.append(StageError(step=f"repair {label}",
                                     message="no moment across the boundary; kept the two halves"))
            continue
        new = joined[0]
        if left:
            a.moments.remove(left)
        if right:
            b.moments.remove(right)
        lo, hi = pos[new.start_id], pos[new.end_id]
        for d in (a, b):  # drop leftovers that the joined moment now covers
            d.moments = [m for m in d.moments if pos[m.end_id] < lo or pos[m.start_id] > hi]
        a.moments.append(new)
        a.repaired.add(id(new))
        a.moment_models[id(new)] = ctx.labels.get(label)
    return errors
