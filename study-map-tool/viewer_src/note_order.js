(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The order of the notes that lie on top of each other. It counts only where two notes overlap as they are
  // drawn: a step goes past the next note that overlaps a selected one, and not past those that lie elsewhere.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  // Taken off every side of a note, in pixels of the map, and for a line in pixels of the screen. Two notes
  // that only touch, side by side, do not overlap
  const MARGIN = 0.5;

  // === Parts of a Note ===
  // What a note covers on the map: areas, and strokes with half their width as `reach`. Points are { x, y }
  function createPart(points, isArea, reach) {
    const xs = points.map(function (point) { return point.x; });
    const ys = points.map(function (point) { return point.y; });
    return {
      isArea: isArea,
      reach: reach,
      edges: points.map(function (point, index) {
        return { from: point, to: points[index + 1] || (isArea ? points[0] : point) };
      }),
      left: Math.min.apply(null, xs) - reach,
      top: Math.min.apply(null, ys) - reach,
      right: Math.max.apply(null, xs) + reach,
      bottom: Math.max.apply(null, ys) + reach
    };
  }

  function createStroke(points, reach) {
    return createPart(points, false, Math.max(0, reach));
  }

  function createArea(points, margin) {
    const whole = createPart(points, true, 0);
    function shrink(value, from, to) {
      const middle = (from + to) / 2;
      return middle + (value - middle) * Math.max(0, 1 - 2 * margin / (to - from));
    }
    return createPart(points.map(function (point) {
      return { x: shrink(point.x, whole.left, whole.right), y: shrink(point.y, whole.top, whole.bottom) };
    }), true, 0);
  }

  function createBox(rect) {
    return createArea([[0, 0], [1, 0], [1, 1], [0, 1]].map(function (corner) {
      return StudyMap.rotation.toMap({
        x: rect.x + rect.width * corner[0],
        y: rect.y + rect.height * corner[1]
      }, rect);
    }), MARGIN);
  }

  // Goes on below a sticky note or shape that is too small for it. How far shows only once it is drawn
  function createWriting(rect, writing) {
    return createBox({
      x: rect.x + writing.offsetLeft,
      y: rect.y + writing.offsetTop,
      width: writing.offsetWidth,
      height: writing.scrollHeight
    });
  }

  // A part of a line with straight sides. The corners are steps along and across the line, from one of its ends
  function createLineEnd(end, angle, corners, pixel) {
    const cos = Math.cos(angle) * pixel;
    const sin = Math.sin(angle) * pixel;
    return createArea(corners.map(function (corner) {
      return {
        x: end.x + corner[0] * cos - corner[1] * sin,
        y: end.y + corner[0] * sin + corner[1] * cos
      };
    }), MARGIN * pixel);
  }

  // As thick as on the screen. The round ends are left out: a line that is joined to a note only touches it
  function getLineParts(line, label) {
    const lineShape = StudyMap.lineShape;
    const pixel = 1 / StudyMap.state.viewport.scale;
    const ends = StudyMap.annotations.resolveConnectorEndpoints(line);
    const shape = lineShape.measure(ends.start, ends.end, line.data);
    const sizes = StudyMap.annotations.getLineSizes(line.data);
    const half = sizes.body / 2;
    const head = sizes.headLength ? lineShape.cutHead(shape.legs, sizes.headLength * pixel) : null;
    const body = lineShape.cutStart(head ? head.body : lineShape.cutEnd(shape.legs, half * pixel), half * pixel);
    const parts = [];
    if (body.length) parts.push(createStroke(lineShape.samplePoints(body), (half - MARGIN) * pixel));
    if (head) {
      parts.push(createLineEnd(head.tip, head.angle, [
        [0, 0], [-sizes.headLength, -sizes.headHalf], [-sizes.headLength, sizes.headHalf]
      ], pixel));
    }
    // A block arrow starts with a flat end
    if (line.data.isBlock && body.length) {
      const first = shape.legs[0];
      parts.push(createLineEnd(first.from, Math.atan2(first.c1.y - first.from.y, first.c1.x - first.from.x), [
        [0, -half], [half, -half], [half, half], [0, half]
      ], pixel));
    }
    if (label) {
      const width = label.offsetWidth;
      const height = label.offsetHeight;
      parts.push(createBox({
        x: shape.middle.x - width / 2, y: shape.middle.y - height / 2, width: width, height: height
      }));
    }
    return parts;
  }

  function getParts(item, element) {
    if (!element) return [];
    if (item.type === "connector") return getLineParts(item, element.querySelector(".ann-connector-label"));
    const rect = StudyMap.annotations.getItemWorldRect(item);
    if (item.type === "image") return [createBox(rect)];
    // A text note is drawn as high as its text
    if (item.type === "text") {
      return [createBox({ x: rect.x, y: rect.y, width: rect.width, height: element.offsetHeight })];
    }
    function toMap(point) {
      return { x: rect.x + point[0], y: rect.y + point[1] };
    }
    if (item.type === "freehand") return [createStroke(item.data.points.map(toMap), item.data.strokeWidth / 2)];
    if (item.type === "sticky") return [createBox(rect), createWriting(rect, element.querySelector(".ann-sticky-body"))];
    const outline = StudyMap.shapeOutline.measure(item.data.shapeType, rect.width, rect.height, 0);
    return [
      createArea(outline.points.map(toMap), MARGIN),
      createWriting(rect, element.querySelector(".ann-shape-text"))
    ];
  }

  // === Overlap ===
  function isNear(a, b) {
    return a.left <= b.right && b.left <= a.right && a.top <= b.bottom && b.top <= a.bottom;
  }

  function getEdgesNear(part, other) {
    return part.edges.filter(function (edge) {
      return isNear({
        left: Math.min(edge.from.x, edge.to.x) - part.reach,
        right: Math.max(edge.from.x, edge.to.x) + part.reach,
        top: Math.min(edge.from.y, edge.to.y) - part.reach,
        bottom: Math.max(edge.from.y, edge.to.y) + part.reach
      }, other);
    });
  }

  // Positive on one side of the line through the edge, negative on the other, and 0 on that line
  function getSide(edge, point) {
    return (edge.to.x - edge.from.x) * (point.y - edge.from.y) - (edge.to.y - edge.from.y) * (point.x - edge.from.x);
  }

  function getDistance(point, edge) {
    const dx = edge.to.x - edge.from.x;
    const dy = edge.to.y - edge.from.y;
    const share = ((point.x - edge.from.x) * dx + (point.y - edge.from.y) * dy) / (dx * dx + dy * dy || 1);
    const t = Math.max(0, Math.min(1, share));
    return Math.hypot(point.x - edge.from.x - dx * t, point.y - edge.from.y - dy * t);
  }

  function doEdgesMeet(a, b, reach) {
    const isCrossing = getSide(a, b.from) * getSide(a, b.to) <= 0 && getSide(b, a.from) * getSide(b, a.to) <= 0;
    if (isCrossing && Math.max(a.from.x, a.to.x) >= Math.min(b.from.x, b.to.x) &&
        Math.max(b.from.x, b.to.x) >= Math.min(a.from.x, a.to.x) &&
        Math.max(a.from.y, a.to.y) >= Math.min(b.from.y, b.to.y) &&
        Math.max(b.from.y, b.to.y) >= Math.min(a.from.y, a.to.y)) return true;
    return reach > 0 && Math.min(
      getDistance(a.from, b), getDistance(a.to, b), getDistance(b.from, a), getDistance(b.to, a)
    ) <= reach;
  }

  function isInside(point, area) {
    return area.edges.filter(function (edge) {
      return (edge.from.y > point.y) !== (edge.to.y > point.y) &&
        point.x < edge.from.x + (edge.to.x - edge.from.x) * (point.y - edge.from.y) / (edge.to.y - edge.from.y);
    }).length % 2 === 1;
  }

  function doPartsOverlap(a, b) {
    if (!isNear(a, b)) return false;
    const edges = getEdgesNear(b, a);
    const isMeeting = getEdgesNear(a, b).some(function (edge) {
      return edges.some(function (other) {
        return doEdgesMeet(edge, other, a.reach + b.reach);
      });
    });
    return isMeeting || (b.isArea && isInside(a.edges[0].from, b)) || (a.isArea && isInside(b.edges[0].from, a));
  }

  // === Order ===
  function isSelected(item) {
    return StudyMap.state.selection.ids.indexOf(item.id) !== -1;
  }

  // All notes in the order in which a note passes them
  function getWay(isForward) {
    const items = StudyMap.annotations.getItemsInOrder();
    return isForward ? items : items.reverse();
  }

  // The next one that a selected note has to pass to look any different
  function findNext(way) {
    const elements = new Map();
    global.document.querySelectorAll("#annotation-items-layer > .ann-item").forEach(function (element) {
      elements.set(element.getAttribute("data-ann-id"), element);
    });
    let selectedParts = [];
    return way.find(function (item) {
      if (!isSelected(item)) {
        return selectedParts.length > 0 && getParts(item, elements.get(item.id)).some(function (part) {
          return selectedParts.some(function (other) {
            return doPartsOverlap(part, other);
          });
        });
      }
      selectedParts = selectedParts.concat(getParts(item, elements.get(item.id)));
      return false;
    });
  }

  function canMove(isForward) {
    return Boolean(findNext(getWay(isForward)));
  }

  // The selected notes move together, to the other side of the next one or past all. They keep their order
  // among themselves, and so do the others
  function move(isForward, isAllTheWay) {
    const way = getWay(isForward);
    const next = findNext(way);
    if (!next) return;
    const end = isAllTheWay ? way.length : way.indexOf(next) + 1;
    const start = way.slice(0, end);
    const order = start.filter(function (item) {
      return !isSelected(item);
    }).concat(start.filter(isSelected), way.slice(end));
    StudyMap.annotations.setItemOrder(isForward ? order : order.reverse());
  }

  // === Public Exports ===
  StudyMap.noteOrder = {
    canMove: canMove,
    move: move
  };
})(window);
