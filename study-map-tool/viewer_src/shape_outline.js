(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // The outline of each shape and the place for the writing inside it, for a box of the given size. The path
  // draws the outline, the points stand for it where it is compared with other notes.
  // Nothing here touches the document.
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  // Between the writing and an outline that runs along it
  const TEXT_GAP = 8;
  const MAX_CORNER_RADIUS = 40;
  const POINTS_PER_QUARTER = 12;
  // Of a shape made by a click. A star and a triangle would look squashed in the first one
  const USUAL_SIZE = { width: 180, height: 110 };
  const OTHER_USUAL_SIZES = {
    star: { width: 150, height: 142 },
    triangle: { width: 150, height: 130 }
  };

  // === Parts of an Outline ===
  function toPath(corners) {
    return "M " + corners.map(function (corner) {
      return corner.join(" ");
    }).join(" L ") + " Z";
  }

  function getInside(box, gap) {
    return {
      x: box.x + gap,
      y: box.y + gap,
      width: Math.max(0, box.width - gap * 2),
      height: Math.max(0, box.height - gap * 2)
    };
  }

  // Left, top, right and bottom are shares of the width and the height
  function getPart(box, left, top, right, bottom) {
    return {
      x: box.x + box.width * left,
      y: box.y + box.height * top,
      width: box.width * (right - left),
      height: box.height * (bottom - top)
    };
  }

  // Points along quarters of an ellipse, clockwise. The first quarter begins at the right
  function getArc(middleX, middleY, radiusX, radiusY, firstQuarter, quarters) {
    return Array.from({ length: quarters * POINTS_PER_QUARTER + 1 }, function (_, index) {
      const angle = (firstQuarter + index / POINTS_PER_QUARTER) * Math.PI / 2;
      return [middleX + Math.cos(angle) * radiusX, middleY + Math.sin(angle) * radiusY];
    });
  }

  // The points of a box with round corners, clockwise. `below` is what sticks out of its lower side
  function getRoundBox(left, top, right, bottom, radius, below) {
    return getArc(right - radius, top + radius, radius, radius, 3, 1).concat(
      getArc(right - radius, bottom - radius, radius, radius, 0, 1),
      below,
      getArc(left + radius, bottom - radius, radius, radius, 1, 1),
      getArc(left + radius, top + radius, radius, radius, 2, 1)
    );
  }

  function drawPolygon(corners, text) {
    return { path: toPath(corners), points: corners, text: text };
  }

  // A shape with straight sides, whose corners and place for the writing are shares of the width and the height
  function createPolygon(corners, text) {
    return function (box) {
      return drawPolygon(corners.map(function (corner) {
        return [box.x + box.width * corner[0], box.y + box.height * corner[1]];
      }), getPart(box, text[0], text[1], text[2], text[3]));
    };
  }

  // Clockwise from the top. The five points touch the sides of the box
  function getStarCorners() {
    const halfWidth = Math.sin(Math.PI * 2 / 5);
    const height = 1 + Math.cos(Math.PI / 5);
    return Array.from({ length: 10 }, function (_, index) {
      const angle = Math.PI * index / 5;
      const reach = index % 2 === 0 ? 1 : 0.5;
      return [0.5 + Math.sin(angle) * reach / halfWidth / 2, (1 - Math.cos(angle) * reach) / height];
    });
  }

  function drawRounded(box) {
    const radius = Math.min(MAX_CORNER_RADIUS, Math.min(box.width, box.height) * 0.22);
    const right = box.x + box.width;
    const bottom = box.y + box.height;
    const turn = " A " + radius + " " + radius + " 0 0 1 ";
    return {
      path: "M " + (box.x + radius) + " " + box.y +
        " H " + (right - radius) + turn + right + " " + (box.y + radius) +
        " V " + (bottom - radius) + turn + (right - radius) + " " + bottom +
        " H " + (box.x + radius) + turn + box.x + " " + (bottom - radius) +
        " V " + (box.y + radius) + turn + (box.x + radius) + " " + box.y + " Z",
      points: getRoundBox(box.x, box.y, right, bottom, radius, []),
      // The corner of the place for the writing stays inside the round corner
      text: getInside(box, Math.max(TEXT_GAP, radius * 0.3))
    };
  }

  function drawEllipse(box) {
    const right = box.x + box.width;
    const middle = box.y + box.height / 2;
    const half = " A " + box.width / 2 + " " + box.height / 2 + " 0 0 1 ";
    return {
      path: "M " + box.x + " " + middle + half + right + " " + middle + half + box.x + " " + middle + " Z",
      points: getArc(box.x + box.width / 2, middle, box.width / 2, box.height / 2, 0, 4),
      text: getPart(box, 0.15, 0.15, 0.85, 0.85)
    };
  }

  function drawCallout(box, width, height) {
    const left = box.x;
    const top = box.y;
    const right = box.x + box.width;
    const bottom = Math.max(16, height - Math.min(18, height * 0.22) - top);
    const radius = Math.min(10, width / 4, bottom / 4);
    const tail = [
      [Math.min(right - radius, Math.max(left + 36, width * 0.35)), bottom],
      [Math.max(left + 14, width * 0.2), box.y + box.height],
      [Math.max(left + 16, width * 0.22), bottom]
    ];
    return {
      path: [
        "M", left + radius, top,
        "L", right - radius, top,
        "Q", right, top, right, top + radius,
        "L", right, bottom - radius,
        "Q", right, bottom, right - radius, bottom,
        "L", tail.join(" L "),
        "L", left + radius, bottom,
        "Q", left, bottom, left, bottom - radius,
        "L", left, top + radius,
        "Q", left, top, left + radius, top,
        "Z"
      ].join(" "),
      points: getRoundBox(left, top, right, bottom, radius, tail),
      text: getInside({ x: left, y: top, width: box.width, height: bottom - top }, TEXT_GAP)
    };
  }

  // The body is half as high as the head, which is as long as the body is high where there is room for it
  function drawArrow(box) {
    const right = box.x + box.width;
    const bottom = box.y + box.height;
    const headLength = Math.min(box.height, box.width) / 2;
    const neck = right - headLength;
    const bodyTop = box.y + box.height / 4;
    const bodyBottom = bottom - box.height / 4;
    return drawPolygon([
      [box.x, bodyTop], [neck, bodyTop], [neck, box.y], [right, box.y + box.height / 2],
      [neck, bottom], [neck, bodyBottom], [box.x, bodyBottom]
    ], {
      // The first half of the head is still higher than the body
      x: box.x + TEXT_GAP,
      y: bodyTop,
      width: Math.max(0, neck + headLength / 2 - box.x - TEXT_GAP),
      height: box.height / 2
    });
  }

  // === Shapes ===
  const SHAPES = {
    rect: function (box) {
      const right = box.x + box.width;
      const bottom = box.y + box.height;
      return drawPolygon([[box.x, box.y], [right, box.y], [right, bottom], [box.x, bottom]], getInside(box, TEXT_GAP));
    },
    rounded: drawRounded,
    circle: drawEllipse,
    diamond: createPolygon([[0.5, 0], [1, 0.5], [0.5, 1], [0, 0.5]], [0.25, 0.25, 0.75, 0.75]),
    star: createPolygon(getStarCorners(), [0.27, 0.35, 0.73, 0.76]),
    triangle: createPolygon([[0.5, 0], [1, 1], [0, 1]], [0.26, 0.52, 0.74, 0.96]),
    callout: drawCallout,
    arrow: drawArrow
  };

  // The line is drawn along the outline, half of it on either side, and stays within the given size
  function measure(kind, width, height, lineWidth) {
    const box = {
      x: lineWidth / 2,
      y: lineWidth / 2,
      width: Math.max(4, width - lineWidth),
      height: Math.max(4, height - lineWidth)
    };
    return SHAPES[kind](box, width, height);
  }

  function getUsualSize(kind) {
    return OTHER_USUAL_SIZES[kind] || USUAL_SIZE;
  }

  // === Public Exports ===
  StudyMap.shapeOutline = {
    measure: measure,
    getUsualSize: getUsualSize
  };
})(window);
