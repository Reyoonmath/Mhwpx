"""Named Euclidean constructions in the plan's top-left-origin canvas."""

import math
import re
from functools import partial
from graphlib import CycleError, TopologicalSorter

_ROUND_OFF = 32 * math.ulp(1.0)


def _number(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError("유한한 수가 필요합니다.")
    return float(value)


def _coordinate_error(*points):
    return 8 * max(math.ulp(value) for point in points for value in point)


def _direction(start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length == 0:
        raise ValueError("직선을 정하는 두 점이 겹칩니다.")
    if not math.isfinite(length):
        raise ValueError("두 점 사이의 거리 범위를 확인하세요.")
    return dx / length, dy / length


def _direction_error(start, end):
    # Subtracting two rounded coordinates loses more direction accuracy on a short line.
    return _ROUND_OFF + _coordinate_error(start, end) / math.dist(start, end)


def _offset(origin, direction, length):
    return origin[0] + length * direction[0], origin[1] + length * direction[1]


def _component(start, end, unit):
    return (end[0] - start[0]) * unit[0] + (end[1] - start[1]) * unit[1]


def _division(a, b, *, m=1, n=1):
    m, n = _number(m), _number(n)
    if min(m, n) <= 0:
        raise ValueError("내분비의 두 수는 양수여야 합니다.")
    scale = max(m, n)
    m, n = m / scale, n / scale
    wa, wb = n / (m + n), m / (m + n)
    return tuple(wa * x + wb * y for x, y in zip(a, b))


def _projection(point, start, end):
    unit = _direction(start, end)
    return _offset(start, unit, _component(start, point, unit))


def _line_intersection(a, b, c, d):
    u, v = _direction(a, b), _direction(c, d)
    determinant = u[0] * v[1] - u[1] * v[0]
    if abs(determinant) <= _direction_error(a, b) + _direction_error(c, d):
        raise ValueError("두 직선이 평행하거나 일치하여 교점을 정할 수 없습니다.")
    distance = ((c[0] - a[0]) * v[1] - (c[1] - a[1]) * v[0]) / determinant
    return _offset(a, u, distance)


def _radius(center, rim):
    radius = math.dist(center, rim)
    if radius == 0:
        raise ValueError("원의 중심과 원 위의 점이 겹칩니다.")
    return _number(radius)


def _circle_intersection(start, end, center, rim, *, branch):
    radius = _radius(center, rim)
    foot = _projection(center, start, end)
    distance = math.dist(center, foot)
    tolerance = _coordinate_error(start, end, center, rim) + _direction_error(
        start, end
    ) * math.dist(start, center)
    if math.isclose(distance, radius, rel_tol=_ROUND_OFF, abs_tol=tolerance):
        return foot
    if distance > radius:
        raise ValueError("직선이 원과 만나지 않습니다.")
    ratio = distance / radius
    half_chord = radius * math.sqrt((1 - ratio) * (1 + ratio))
    return _offset(
        foot, _direction(start, end), -half_chord if branch == "first" else half_chord
    )


def _circle_tangent(point, center, rim, *, side):
    radius = _radius(center, rim)
    distance = math.dist(center, point)
    if math.isclose(
        distance,
        radius,
        rel_tol=_ROUND_OFF,
        abs_tol=_coordinate_error(point, center, rim),
    ):
        return point
    if distance < radius:
        raise ValueError("원 안의 점에서는 접선을 그을 수 없습니다.")
    ux, uy = _direction(center, point)
    ratio = radius / distance
    base = _offset(center, (ux, uy), radius * ratio)
    height = radius * math.sqrt((1 - ratio) * (1 + ratio))
    # From center toward point, a left turn on the printed page has direction (uy, -ux).
    return _offset(base, (uy, -ux), height if side == "left" else -height)


def _circles_intersection(o, a, p, b, *, side):
    r, s, distance = _radius(o, a), _radius(p, b), math.dist(o, p)
    tolerance = _coordinate_error(o, a, p, b) + _ROUND_OFF * max(r, s, distance)
    if distance == 0:
        raise ValueError("동심원에서는 교점을 하나로 정할 수 없습니다.")
    if distance > r + s + tolerance or distance < abs(r - s) - tolerance:
        raise ValueError("두 원이 만나지 않습니다.")
    ux, uy = _direction(o, p)
    axial = (distance + (r - s) / distance * (r + s)) / 2
    if abs(abs(axial) - r) <= tolerance:
        return _offset(o, (ux, uy), math.copysign(r, axial))
    base = _offset(o, (ux, uy), axial)
    ratio = min(1.0, abs(axial) / r)
    height = r * math.sqrt((1 - ratio) * (1 + ratio))
    return _offset(base, (uy, -ux), height if side == "left" else -height)


def _reflection(point, center):
    return tuple(c + (c - x) for x, c in zip(point, center))


def _rotation(point, center, *, angle):
    rad = math.radians(math.remainder(_number(angle), 360))
    cos, sin = math.cos(rad), math.sin(rad)
    x, y = point[0] - center[0], point[1] - center[1]
    return center[0] + x * cos + y * sin, center[1] - x * sin + y * cos


def _conic_intersection(start, end, center, vertex, *, b, kind, branch):
    major, minor = math.dist(center, vertex), _number(b)
    if min(major, minor) <= 0:
        raise ValueError("이차곡선의 두 반축 길이는 양수여야 합니다.")
    axis = _direction(center, vertex)
    normal = -axis[1], axis[0]
    u = _direction(start, end)
    foot = _projection(center, start, end)
    x, y = _component(center, foot, axis) / major, _component(center, foot, normal) / minor
    dx = (u[0] * axis[0] + u[1] * axis[1]) / major
    dy = (u[0] * normal[0] + u[1] * normal[1]) / minor
    sign = 1 if kind == "ellipse" else -1
    quadratic = dx * dx + sign * dy * dy
    linear = x * dx + sign * y * dy
    constant = x * x + sign * y * y - 1
    if abs(quadratic) <= _ROUND_OFF * (dx * dx + dy * dy):
        if abs(linear) <= _ROUND_OFF * (abs(x * dx) + abs(y * dy)):
            raise ValueError("직선과 이차곡선의 유한 교점이 없습니다.")
        return _offset(foot, u, -constant / (2 * linear))
    discriminant = linear * linear - quadratic * constant
    error = _ROUND_OFF * (linear * linear + abs(quadratic) * (x*x + y*y + 1))
    if abs(discriminant) <= error:
        return _offset(foot, u, -linear / quadratic)
    if discriminant < 0:
        raise ValueError("직선이 이차곡선과 만나지 않습니다.")
    numerator = -linear - math.copysign(math.sqrt(discriminant), linear)
    roots = numerator / quadratic, constant / numerator
    return _offset(foot, u, min(roots) if branch == "first" else max(roots))


def _parabola_intersection(start, end, focus, d1, d2, *, branch):
    directrix = _direction(d1, d2)
    normal = -directrix[1], directrix[0]
    focus_height = _component(d1, focus, normal)
    directrix_error = _direction_error(d1, d2)
    if abs(focus_height) <= _coordinate_error(d1, focus) + directrix_error * math.dist(
        d1, focus
    ):
        raise ValueError("초점이 준선 위에 있어 포물선을 정할 수 없습니다.")

    # X = foot + t*u. Its squared distance to F is distance² + t²; its signed
    # distance to the directrix is height + t*across. Equate their squares.
    u = _direction(start, end)
    foot = _offset(start, u, _component(start, focus, u))
    distance = math.dist(foot, focus)
    height = _component(d1, foot, normal)
    along = u[0] * directrix[0] + u[1] * directrix[1]
    across = u[0] * normal[0] + u[1] * normal[1]
    constant = (distance - abs(height)) * (distance + abs(height))
    angular_error = directrix_error + _direction_error(start, end)
    if (
        abs(along) <= angular_error
    ):  # Parallel to the parabola's axis: one intersection.
        return _offset(foot, u, constant / (2 * focus_height * across))

    # One quarter of the discriminant is height² - (along * distance)².
    limit = abs(along) * distance
    half_linear = height * across
    tolerance = _coordinate_error(foot, focus, d1) + angular_error * max(
        math.dist(d1, foot), math.dist(start, focus)
    )
    if math.isclose(abs(height), limit, rel_tol=_ROUND_OFF, abs_tol=tolerance):
        return _offset(foot, u, half_linear / along**2)
    if abs(height) < limit:
        raise ValueError("직선이 포물선과 만나지 않습니다.")
    root = math.sqrt(abs(height) - limit) * math.sqrt(abs(height) + limit)
    numerator = half_linear + math.copysign(root, half_linear)
    t1, t2 = numerator / along**2, constant / numerator
    return _offset(foot, u, min(t1, t2) if branch == "first" else max(t1, t2))


def _branch(value):
    if value not in ("first", "last"):
        raise ValueError("교점에는 branch로 first 또는 last를 지정하세요.")
    return value


def _side(value):
    if value not in ("left", "right"):
        raise ValueError("두 가지 해 중 side로 left 또는 right를 지정하세요.")
    return value


def _relation(spec):
    match spec:
        case {"op": "midpoint", "segment": [a, b], **rest} if not rest:
            return (a, b), _division
        case {"op": "division", "segment": [a, b], "ratio": [m, n], **rest} if not rest:
            return (a, b), partial(_division, m=m, n=n)
        case {"op": "projection", "point": p, "line": [a, b], **rest} if not rest:
            return (p, a, b), _projection
        case {"op": "intersection", "lines": [[a, b], [c, d]], **rest} if not rest:
            return (a, b, c, d), _line_intersection
        case {"op": "reflection", "point": p, "center": o, **rest} if not rest:
            return (p, o), _reflection
        case {"op": "rotation", "point": p, "center": o, "angle_deg": angle, **rest} if not rest:
            return (p, o), partial(_rotation, angle=angle)
        case {"op": "intersection", "circles": [[o, a], [p, b]], "side": side, **rest} if not rest:
            return (o, a, p, b), partial(_circles_intersection, side=_side(side))
        case {"op": "intersection", "line": [a, b], "branch": branch, **curves} if (
            len(curves) == 1 and next(iter(curves)) in ("ellipse", "hyperbola")
        ):
            kind, curve = next(iter(curves.items()))
            if isinstance(curve, dict) and curve.keys() == {"center", "vertex", "b"}:
                return (a, b, curve["center"], curve["vertex"]), partial(
                    _conic_intersection, b=curve["b"], kind=kind, branch=_branch(branch))
        case {
            "op": "intersection",
            "line": [a, b],
            "circle": [o, r],
            "branch": branch,
            **rest,
        } if not rest:
            return (a, b, o, r), partial(_circle_intersection, branch=_branch(branch))
        case {
            "op": "intersection",
            "line": [a, b],
            "parabola": {"focus": f, "directrix": [c, d], **curve},
            "branch": branch,
            **rest,
        } if not rest and not curve:
            return (a, b, f, c, d), partial(
                _parabola_intersection, branch=_branch(branch)
            )
        case {"op": "tangent", "from": p, "circle": [o, r], "side": side, **rest} if (
            not rest
        ):
            return (p, o, r), partial(_circle_tangent, side=_side(side))
    raise ValueError("작도 관계의 op와 인수를 확인하세요.")


def resolve_points(definitions):
    """Resolve named points, including forward references, without mutating the editable plan."""
    if not isinstance(definitions, dict):
        raise TypeError("points에는 점 이름과 정의를 지정하세요.")
    coordinates = {}
    relations = {}
    order = TopologicalSorter()
    for name, spec in definitions.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_-]*", name
        ):
            raise ValueError(f"작도점 이름을 확인하세요: {name!r}")
        try:
            if isinstance(spec, (list, tuple)) and len(spec) == 2:
                coordinates[name] = tuple(_number(v) for v in spec)
                continue
            refs, construct = _relation(spec)
            for ref in refs:
                if not isinstance(ref, str) or ref not in definitions:
                    raise ValueError(f"정의되지 않은 점 {ref!r}")
            relations[name] = (refs, construct)
            order.add(name, *refs)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"작도점 {name}: {exc}") from exc
    try:
        for name in order.static_order():
            if name in coordinates:
                continue
            refs, construct = relations[name]
            try:
                point = construct(*(coordinates[ref] for ref in refs))
                coordinates[name] = tuple(_number(v) for v in point)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"작도점 {name}: {exc}") from exc
    except CycleError as exc:
        raise ValueError("작도점 순환 참조: " + " → ".join(exc.args[1])) from exc
    return coordinates


def label_position(label, points):
    if "at_point" not in label:
        return label["at"]
    name = label["at_point"]
    if not isinstance(name, str) or name not in points:
        raise ValueError(f"표기 {label['label_id']}: 정의되지 않은 작도점 {name!r}")
    return points[name]
