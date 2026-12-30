(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // Works out the shape of a line from its two ends, its style and the middle points the user moved.
  // Nothing here touches the document. Every shape is a list of legs { from, c1, c2, to } (cubic curves;
  // a straight leg has its control points on the leg itself), so all styles are measured and cut alike.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const SAMPLES_PER_LEG = 32;
  const SAME_PLACE = 0.01;
  const OTHER_AXIS = { x: "y", y: "x" };

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function round(value, digits) {
    const factor = Math.pow(10, digits);
    return Math.round(value * factor) / factor;
  }

  function distance(a, b) {
    return Math.hypot(b.x - a.x, b.y - a.y);
  }

  function between(a, b, t) {
    return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
  }

  // === Middle Points ===
  // Kept as a place between the two ends (t: 0 is the start, 1 the end) and a distance from it. When the
  // pages at the ends move, the middle points move along with them.
  function toBend(point, start, end) {
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const lengthSquared = dx * dx + dy * dy;
    const t = lengthSquared > 0
      ? round(clamp(((point.x - start.x) * dx + (point.y - start.y) * dy) / lengthSquared, 0, 1), 4)
      : 0;
    const base = between(start, end, t);
    return { t: t, dx: round(point.x - base.x, 2), dy: round(point.y - base.y, 2) };
  }

  function fromBend(bend, start, end) {
    const base = between(start, end, bend.t);
    return { x: base.x + bend.dx, y: base.y + bend.dy };
  }

  function getBendPoints(start, end, bends) {
    return bends.map(function (bend) {
      return fromBend(bend, start, end);
    });
  }

  // One coordinate of an elbow line, kept in the same way
  function toStep(value, from, to) {
    const t = to !== from ? round(clamp((value - from) / (to - from), 0, 1), 4) : 0;
    return { t: t, d: round(value - (from + (to - from) * t), 2) };
  }

  function fromStep(step, from, to) {
    return from + (to - from) * step.t + step.d;
  }

  // The same middle points for ends that were moved by hand: they stay where they are on the map
  function keepInPlace(data, before, after) {
    const elbow = data.elbow;
    return {
      bends: getBendPoints(before.start, before.end, data.bends).map(function (point) {
        return toBend(point, after.start, after.end);
      }),
      elbow: elbow && {
        first: elbow.first,
        at: elbow.at.map(function (step, index) {
          const axis = index % 2 === 0 ? elbow.first : OTHER_AXIS[elbow.first];
          const value = fromStep(step, before.start[axis], before.end[axis]);
          return toStep(value, after.start[axis], after.end[axis]);
        })
      }
    };
  }

  // === Legs of Each Style ===
  function joinStraight(points) {
    return points.slice(1).map(function (point, index) {
      const from = points[index];
      return { from: from, c1: between(from, point, 1 / 3), c2: between(from, point, 2 / 3), to: point };
    });
  }

  // A curve leaves and reaches its ends level or upright, whichever is nearer to its way there
  function getEndPull(from, to, share) {
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const length = clamp(Math.hypot(dx, dy) * 0.42, 40 * share, 180 * share);
    return Math.abs(dx) >= Math.abs(dy)
      ? { x: dx >= 0 ? length : -length, y: 0 }
      : { x: 0, y: dy >= 0 ? length : -length };
  }

  // With one middle point exactly halfway, this is the same curve as without it, so nothing jumps
  // when a middle point is taken hold of
  function joinCurved(points) {
    const last = points.length - 1;
    const share = last === 1 ? 1 : 0.5;
    const startPull = getEndPull(points[0], points[1], share);
    const endPull = getEndPull(points[last - 1], points[last], share);
    const afterStart = { x: points[0].x + startPull.x, y: points[0].y + startPull.y };
    const beforeEnd = { x: points[last].x - endPull.x, y: points[last].y - endPull.y };
    const reach = points.map(function (point, index) {
      if (index === 0) return { out: afterStart };
      if (index === last) return { in: beforeEnd };
      const before = index === 1 ? afterStart : points[index - 1];
      const after = index === last - 1 ? beforeEnd : points[index + 1];
      const lengthBefore = distance(points[index - 1], point);
      const lengthAfter = distance(point, points[index + 1]);
      const part = lengthBefore / ((lengthBefore + lengthAfter) || 1);
      const turn = { x: (after.x - before.x) / 2, y: (after.y - before.y) / 2 };
      return {
        in: { x: point.x - turn.x * part, y: point.y - turn.y * part },
        out: { x: point.x + turn.x * (1 - part), y: point.y + turn.y * (1 - part) }
      };
    });
    return points.slice(1).map(function (point, index) {
      return { from: points[index], c1: reach[index].out, c2: reach[index + 1].in, to: point };
    });
  }

  // === Elbow Lines ===
  // Legs run level and upright in turn. Each leg lies at one coordinate: the first and the last at that of
  // their end, the others at the kept ones. Without kept ones, the line turns twice, halfway.
  function getElbowCorners(start, end, elbow) {
    const isWide = Math.abs(end.x - start.x) >= Math.abs(end.y - start.y);
    const kept = elbow || { first: isWide ? "x" : "y", at: [{ t: 0.5, d: 0 }] };
    let axis = kept.first;
    let position = start[OTHER_AXIS[axis]];
    const corners = [start];
    kept.at.concat([null]).forEach(function (step) {
      const next = step ? fromStep(step, start[axis], end[axis]) : end[axis];
      const corner = {};
      corner[axis] = next;
      corner[OTHER_AXIS[axis]] = position;
      corners.push(corner);
      position = next;
      axis = OTHER_AXIS[axis];
    });
    corners.push(end);
    return dropNeedlessCorners(corners);
  }

  // The direction a leg runs in
  function getAxis(from, to) {
    return Math.abs(to.x - from.x) >= Math.abs(to.y - from.y) ? "x" : "y";
  }

  // Leaves out legs without a length, and joins the two legs that then run on in the same direction
  function dropNeedlessCorners(corners) {
    const kept = [corners[0]];
    corners.slice(1).forEach(function (corner) {
      if (distance(kept[kept.length - 1], corner) < SAME_PLACE) return;
      const runsOn = kept.length > 1 &&
        getAxis(kept[kept.length - 2], kept[kept.length - 1]) === getAxis(kept[kept.length - 1], corner);
      if (runsOn) kept.pop();
      if (distance(kept[kept.length - 1], corner) >= SAME_PLACE) kept.push(corner);
    });
    return kept.length > 1 ? kept : [corners[0], corners[corners.length - 1]];
  }

  // What to keep for a line with these corners. A single leg needs nothing
  function toElbow(corners, start, end) {
    if (corners.length < 3) return null;
    let axis = getAxis(corners[0], corners[1]);
    const elbow = { first: axis, at: [] };
    corners.slice(1, -2).forEach(function (corner) {
      elbow.at.push(toStep(corner[axis], start[axis], end[axis]));
      axis = OTHER_AXIS[axis];
    });
    return elbow;
  }

  // Moves one leg sideways by its part of `offset`. The first and the last leg stay joined to their end
  // by a new leg. Within `tolerance` of a neighbour that runs the same way, the leg is put in line with it.
  function moveElbowLeg(corners, index, offset, tolerance) {
    const last = corners.length - 1;
    const axis = OTHER_AXIS[getAxis(corners[index], corners[index + 1])];
    const moved = corners.map(function (corner) {
      return { x: corner.x, y: corner.y };
    });
    if (index + 1 === last) moved.push({ x: corners[last].x, y: corners[last].y });
    if (index === 0) moved.unshift({ x: corners[0].x, y: corners[0].y });
    const from = index === 0 ? 1 : index;
    let position = corners[index][axis] + offset[axis];
    const before = moved[from - 1][axis];
    const after = moved[from + 2][axis];
    const neighbour = Math.abs(before - position) <= Math.abs(after - position) ? before : after;
    if (Math.abs(neighbour - position) <= tolerance) position = neighbour;
    moved[from][axis] = position;
    moved[from + 1][axis] = position;
    return dropNeedlessCorners(moved);
  }

  // === Shape ===
  function getLegs(start, end, data) {
    if (data.style === "elbow") return joinStraight(getElbowCorners(start, end, data.elbow));
    const points = [start].concat(getBendPoints(start, end, data.bends || []), [end]);
    return data.style === "straight" ? joinStraight(points) : joinCurved(points);
  }

  function pointOnLeg(leg, t) {
    const u = 1 - t;
    const a = u * u * u;
    const b = 3 * u * u * t;
    const c = 3 * u * t * t;
    const d = t * t * t;
    return {
      x: a * leg.from.x + b * leg.c1.x + c * leg.c2.x + d * leg.to.x,
      y: a * leg.from.y + b * leg.c1.y + c * leg.c2.y + d * leg.to.y
    };
  }

  function samplePoints(legs) {
    const points = [legs[0].from];
    legs.forEach(function (leg) {
      for (let i = 1; i <= SAMPLES_PER_LEG; i++) points.push(pointOnLeg(leg, i / SAMPLES_PER_LEG));
    });
    return points;
  }

  function getLength(points) {
    return points.slice(1).reduce(function (sum, point, index) {
      return sum + distance(points[index], point);
    }, 0);
  }

  function getMiddle(points) {
    let rest = getLength(points) / 2;
    for (let i = 1; i < points.length; i++) {
      const step = distance(points[i - 1], points[i]);
      if (step >= rest && step > 0) return between(points[i - 1], points[i], rest / step);
      rest -= step;
    }
    return points[0];
  }

  function measure(start, end, data) {
    const legs = getLegs(start, end, data);
    const points = samplePoints(legs);
    const xs = points.map(function (point) { return point.x; });
    const ys = points.map(function (point) { return point.y; });
    return {
      legs: legs,
      middle: getMiddle(points),
      minX: Math.min.apply(null, xs),
      minY: Math.min.apply(null, ys),
      maxX: Math.max.apply(null, xs),
      maxY: Math.max.apply(null, ys)
    };
  }

  // The nearest place on a line, to tell whether a middle point still bends it
  function getNearestPoint(legs, target) {
    const points = samplePoints(legs);
    let best = points[0];
    for (let i = 1; i < points.length; i++) {
      const from = points[i - 1];
      const dx = points[i].x - from.x;
      const dy = points[i].y - from.y;
      const lengthSquared = dx * dx + dy * dy;
      const t = lengthSquared > 0
        ? clamp(((target.x - from.x) * dx + (target.y - from.y) * dy) / lengthSquared, 0, 1)
        : 0;
      const point = between(from, points[i], t);
      if (distance(point, target) < distance(best, target)) best = point;
    }
    return best;
  }

  // === Cutting & Drawing ===
  function splitLeg(leg, t) {
    const a = between(leg.from, leg.c1, t);
    const b = between(leg.c1, leg.c2, t);
    const c = between(leg.c2, leg.to, t);
    const ab = between(a, b, t);
    const bc = between(b, c, t);
    return { from: leg.from, c1: a, c2: ab, to: between(ab, bc, t) };
  }

  // Shortens a line until it is `length` away from its end, measured straight, to make room for an arrowhead
  function cutEnd(legs, length) {
    const end = legs[legs.length - 1].to;
    for (let i = legs.length - 1; i >= 0; i--) {
      for (let step = SAMPLES_PER_LEG - 1; step >= 0; step--) {
        let far = step / SAMPLES_PER_LEG;
        if (distance(pointOnLeg(legs[i], far), end) < length) continue;
        let near = far + 1 / SAMPLES_PER_LEG;
        for (let turn = 0; turn < 12; turn++) {
          const half = (far + near) / 2;
          if (distance(pointOnLeg(legs[i], half), end) < length) near = half;
          else far = half;
        }
        return legs.slice(0, i).concat([splitLeg(legs[i], far)]);
      }
    }
    return [];
  }

  function reverseLegs(legs) {
    return legs.map(function (leg) {
      return { from: leg.to, c1: leg.c2, c2: leg.c1, to: leg.from };
    }).reverse();
  }

  function cutStart(legs, length) {
    return legs.length ? reverseLegs(cutEnd(reverseLegs(legs), length)) : legs;
  }

  // Where an arrowhead of this length is, and the body that is left of the line. The body stops where the head
  // begins, and the head points from there to the end of the line: zoomed out, the bend at the end of a curve
  // is shorter than the head and must not turn it away from the visible line.
  function cutHead(legs, length) {
    const tip = legs[legs.length - 1].to;
    const body = cutEnd(legs, length);
    const base = body.length ? body[body.length - 1].to : legs[0].from;
    return { body: body, tip: tip, angle: Math.atan2(tip.y - base.y, tip.x - base.x) };
  }

  function toPath(legs, originX, originY) {
    if (!legs.length) return "";
    function place(point) {
      return round(point.x - originX, 2) + " " + round(point.y - originY, 2);
    }
    return "M " + place(legs[0].from) + legs.map(function (leg) {
      return " C " + place(leg.c1) + ", " + place(leg.c2) + ", " + place(leg.to);
    }).join("");
  }

  // === Public Exports ===
  StudyMap.lineShape = {
    measure: measure,
    getLegs: getLegs,
    getBendPoints: getBendPoints,
    toBend: toBend,
    keepInPlace: keepInPlace,
    getElbowCorners: getElbowCorners,
    toElbow: toElbow,
    moveElbowLeg: moveElbowLeg,
    pointOnLeg: pointOnLeg,
    samplePoints: samplePoints,
    getNearestPoint: getNearestPoint,
    cutEnd: cutEnd,
    cutStart: cutStart,
    cutHead: cutHead,
    toPath: toPath
  };
})(window);
