(function (global) {
  "use strict";

  // === Namespace & Constants ===
  // Places on a turned image. It is kept as an upright rectangle with an angle: in degrees, clockwise,
  // around its middle
  const StudyMap = (global.StudyMap = global.StudyMap || {});
  const STEP = 15;
  // From an angle of 0 on, for the corner at the lower right, which goes round with the image
  const RESIZE_CURSORS = ["nwse-resize", "ns-resize", "nesw-resize", "ew-resize"];

  // === Angles ===
  function normalize(degrees) {
    return Math.round((((degrees % 360) + 360) % 360) * 100) / 100 % 360;
  }

  function getMiddle(rect) {
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  }

  function getDirection(point, rect) {
    const middle = getMiddle(rect);
    return Math.atan2(point.y - middle.y, point.x - middle.x) * 180 / Math.PI;
  }

  // The angle after the handle has been dragged from one place to another. It stops at a right angle when
  // the pointer is no further from there than snapDistance
  function drag(rect, from, to, isStepped, snapDistance) {
    const degrees = rect.rotation + getDirection(to, rect) - getDirection(from, rect);
    if (isStepped) return normalize(Math.round(degrees / STEP) * STEP);
    const rightAngle = Math.round(degrees / 90) * 90;
    const middle = getMiddle(rect);
    const distance = Math.hypot(to.x - middle.x, to.y - middle.y) * Math.abs(degrees - rightAngle) * Math.PI / 180;
    return normalize(distance <= snapDistance ? rightAngle : degrees);
  }

  function getResizeCursor(degrees) {
    return RESIZE_CURSORS[Math.round(degrees / 45) % 4];
  }

  // === Places ===
  function turn(point, middle, degrees) {
    const angle = degrees * Math.PI / 180;
    const dx = point.x - middle.x;
    const dy = point.y - middle.y;
    return {
      x: middle.x + dx * Math.cos(angle) - dy * Math.sin(angle),
      y: middle.y + dx * Math.sin(angle) + dy * Math.cos(angle)
    };
  }

  // Where a point of the upright rectangle comes to be on the map, and the other way round
  function toMap(point, rect) {
    return rect.rotation ? turn(point, getMiddle(rect), rect.rotation) : point;
  }

  function toUpright(point, rect) {
    return rect.rotation ? turn(point, getMiddle(rect), -rect.rotation) : point;
  }

  // The same rectangle in another size. The dragged corner is given by its sides: -1 for left or top, 1 for
  // right or bottom. The opposite corner stays where it is on the map
  function resize(rect, width, height, corner) {
    const fixed = {
      x: corner.x < 0 ? rect.x + rect.width : rect.x,
      y: corner.y < 0 ? rect.y + rect.height : rect.y
    };
    const resized = {
      x: corner.x < 0 ? fixed.x - width : fixed.x,
      y: corner.y < 0 ? fixed.y - height : fixed.y,
      width: width,
      height: height,
      rotation: rect.rotation
    };
    const before = toMap(fixed, rect);
    const after = toMap(fixed, resized);
    resized.x += before.x - after.x;
    resized.y += before.y - after.y;
    return resized;
  }

  // The space that the turned rectangle takes on the map
  function getBounds(rect) {
    if (!rect.rotation) return rect;
    const angle = rect.rotation * Math.PI / 180;
    const cos = Math.abs(Math.cos(angle));
    const sin = Math.abs(Math.sin(angle));
    const width = rect.width * cos + rect.height * sin;
    const height = rect.width * sin + rect.height * cos;
    const middle = getMiddle(rect);
    return { x: middle.x - width / 2, y: middle.y - height / 2, width: width, height: height };
  }

  // === Public Exports ===
  StudyMap.rotation = {
    normalize: normalize,
    drag: drag,
    getResizeCursor: getResizeCursor,
    toMap: toMap,
    toUpright: toUpright,
    resize: resize,
    getBounds: getBounds
  };
})(window);
