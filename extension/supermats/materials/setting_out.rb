# frozen_string_literal: true

module SuperMats
  module Materials
    # Tile setting-out on a flat face: where the tile grid starts, how the
    # texture is lined up with it, and the joint lines to draw. Plain maths
    # on [x, y, z] / [u, v] arrays (no SketchUp types), so it can be tested
    # on its own; GroutApplier does the SketchUp part.
    # Short maths names (a, b, x, y, u, v) on purpose.
    # rubocop:disable Naming/MethodParameterName, Metrics/AbcSize, Metrics/ModuleLength
    # rubocop:disable Metrics/CyclomaticComplexity, Metrics/PerceivedComplexity
    module SettingOut
      ORIGINS = %w[corner centre point].freeze
      MAX_SEGMENTS = 20_000
      EPS = 1e-9

      module_function

      def sub(a, b) = a.zip(b).map { |x, y| x - y }
      def add(a, b) = a.zip(b).map { |x, y| x + y }
      def scale(a, k) = a.map { |x| x * k }
      def dot(a, b) = a.zip(b).sum { |x, y| x * y }

      def cross(a, b)
        [(a[1] * b[2]) - (a[2] * b[1]), (a[2] * b[0]) - (a[0] * b[2]), (a[0] * b[1]) - (a[1] * b[0])]
      end

      def unit(a)
        len = Math.sqrt(dot(a, a))
        len < EPS ? a : scale(a, 1.0 / len)
      end

      # Texture axes on a face: floors and ceilings follow the model's red
      # and green axes; walls run horizontally with "up" up.
      def axes(normal)
        n = unit(normal)
        if n[2].abs > 0.9
          x = [1.0, 0.0, 0.0]
          y = unit(cross(n, x))
          y = scale(y, -1) if y[1].negative?
        else
          x = unit(cross([0.0, 0.0, 1.0], n))
          y = unit(cross(n, x))
        end
        [x, y]
      end

      # 3D points -> [u, v] on the face plane, measured from anchor.
      def to_2d(points, anchor, x, y)
        points.map do |p|
          d = sub(p, anchor)
          [dot(d, x), dot(d, y)]
        end
      end

      def to_3d(uv, anchor, x, y)
        add(add(anchor, scale(x, uv[0])), scale(y, uv[1]))
      end

      def bounds(points)
        us = points.map(&:first)
        vs = points.map(&:last)
        [us.min, vs.min, us.max, vs.max]
      end

      # Where the tile grid starts ([u, v] on the face). corner: the face's
      # lower left corner; centre: a tile centred on the face; point: a
      # point the user clicked (already [u, v]). pitch: [tile + joint] x and
      # y, in the same units.
      def origin(points, mode, pitch, picked = nil)
        u0, v0, u1, v1 = bounds(points)
        case mode
        when 'centre' then [((u0 + u1) / 2.0) - (pitch[0] / 2.0), ((v0 + v1) / 2.0) - (pitch[1] / 2.0)]
        when 'point' then picked || [u0, v0]
        else [u0, v0]
        end
      end

      # Joint lines on the face: every tile outline of the repeat (cells, in
      # the repeat's own units, y down like the picture), repeated over the
      # face from the origin, clipped to the face. module_size: [w, h].
      # Returns [[[u, v], [u, v]], ...] without duplicates.
      def segments(cells, module_size, origin, outer, holes = [])
        mw, mh = module_size
        u0, v0, u1, v1 = bounds(outer)
        seen = {}
        out = []
        each_repeat(origin, mw, mh, [u0, v0, u1, v1]) do |ou, ov|
          cells.each do |cell|
            pts = cell.map { |x, y| [ou + x, ov + mh - y] } # picture y down -> face v up
            pts.each_with_index do |a, i|
              b = pts[(i + 1) % pts.size]
              key = [a, b].map { |p| p.map { |c| c.round(3) } }.sort
              next if seen[key]

              seen[key] = true
              clip(a, b, outer, holes).each { |s| out << s }
              raise ArgumentError, 'Too many joint lines for this face; use bigger tiles' if out.size > MAX_SEGMENTS
            end
          end
        end
        out
      end

      def each_repeat(origin, mw, mh, box)
        u0, v0, u1, v1 = box
        i0 = ((u0 - origin[0]) / mw).floor - 1
        i1 = ((u1 - origin[0]) / mw).ceil
        j0 = ((v0 - origin[1]) / mh).floor - 1
        j1 = ((v1 - origin[1]) / mh).ceil
        (j0..j1).each do |j|
          (i0..i1).each { |i| yield origin[0] + (i * mw), origin[1] + (j * mh) }
        end
      end

      # The parts of segment a-b inside the polygon (and outside its holes).
      def clip(a, b, outer, holes = [])
        loops = [outer, *holes]
        ts = [0.0, 1.0]
        loops.each do |loop_pts|
          loop_pts.each_with_index do |p, i|
            t = intersect(a, b, p, loop_pts[(i + 1) % loop_pts.size])
            ts << t if t
          end
        end
        ts = ts.sort.uniq
        parts = []
        ts.each_cons(2) do |t0, t1|
          next if t1 - t0 < 1e-6

          mid = lerp(a, b, (t0 + t1) / 2.0)
          # Lines along the face's own edges are already there as edges.
          next if loops.any? { |l| on_edge?(mid, l) }
          next unless inside?(mid, outer) && holes.none? { |h| inside?(mid, h) }

          if parts.any? && (parts.last[1] == lerp(a, b, t0))
            parts.last[1] = lerp(a, b, t1)
          else
            parts << [lerp(a, b, t0), lerp(a, b, t1)]
          end
        end
        parts
      end

      def lerp(a, b, t) = [a[0] + ((b[0] - a[0]) * t.to_f), a[1] + ((b[1] - a[1]) * t.to_f)]

      # Parameter t along a-b where it crosses segment c-d, or nil.
      def intersect(a, b, c, d)
        r = [b[0] - a[0], b[1] - a[1]]
        s = [d[0] - c[0], d[1] - c[1]]
        den = ((r[0] * s[1]) - (r[1] * s[0])).to_f
        return nil if den.abs < EPS

        qp = [c[0] - a[0], c[1] - a[1]]
        t = ((qp[0] * s[1]) - (qp[1] * s[0])) / den
        w = ((qp[0] * r[1]) - (qp[1] * r[0])) / den
        t if t.between?(0, 1) && w.between?(0, 1)
      end

      def on_edge?(pt, poly, tol = 1e-6)
        poly.each_with_index.any? do |c, i|
          d = poly[(i + 1) % poly.size]
          seg = [d[0] - c[0], d[1] - c[1]]
          len2 = (seg[0]**2) + (seg[1]**2)
          next false if len2 < EPS

          t = (((pt[0] - c[0]) * seg[0]) + ((pt[1] - c[1]) * seg[1])) / len2.to_f
          t = t.clamp(0.0, 1.0)
          Math.hypot(pt[0] - (c[0] + (t * seg[0])), pt[1] - (c[1] + (t * seg[1]))) < tol * [1.0, Math.sqrt(len2)].max
        end
      end

      # Even-odd ray test.
      def inside?(pt, poly)
        x, y = pt
        inside = false
        poly.each_with_index do |(x1, y1), i|
          x2, y2 = poly[(i + 1) % poly.size]
          next unless (y1 > y) != (y2 > y)

          cross_x = x1 + ((y - y1) * (x2 - x1) / (y2 - y1).to_f)
          inside = !inside if x < cross_x
        end
        inside
      end
    end
    # rubocop:enable Naming/MethodParameterName, Metrics/AbcSize, Metrics/ModuleLength
    # rubocop:enable Metrics/CyclomaticComplexity, Metrics/PerceivedComplexity
  end
end
