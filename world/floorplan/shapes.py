"""Geometry in five-foot squares. Positive angles run clockwise on the sheet."""
import math


def sample(arc):
    """Chord approximation used only by readers without circular walls."""
    x, y, radius, start, end = arc
    n = max(1, math.ceil(abs(end - start) / (math.pi / 32)))
    return [[round(x + radius * math.cos(start + (end - start) * i / n), 7),
             round(y + radius * math.sin(start + (end - start) * i / n), 7)] for i in range(n + 1)]


def points(shape):
    if shape['type'] == 'circle':
        return sample([*shape['c'], shape['r'], 0, math.tau])[:-1]
    return shape['points']


def sides(vertices):
    return zip(vertices, vertices[1:] + vertices[:1])


def area(shape):
    if shape['type'] == 'circle':
        return math.pi * shape['r'] ** 2
    return abs(sum(x * v - u * y for (x, y), (u, v) in sides(points(shape)))) / 2


def contains(vertices, x, y):
    """Even-odd test, including for concave room floors."""
    return sum((b > y) != (d > y) and x < a + (y - b) * (c - a) / (d - b)
               for (a, b), (c, d) in sides(vertices)) % 2 == 1
