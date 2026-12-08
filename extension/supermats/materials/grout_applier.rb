# frozen_string_literal: true

require_relative 'setting_out'

module SuperMats
  module Materials
    # Puts a grouted material on faces with its tile grid starting where the
    # user chose, and optionally draws the joint lines (setting out) in a
    # group on their own tag. Points are passed to SketchUp as [x, y, z]
    # arrays, which every API method used here accepts.
    class GroutApplier
      MM_PER_INCH = 25.4
      TAG = 'SuperMats setting out'
      LIFT_IN = 0.02 # lines float 0.5 mm above the face, so they never cut it

      # module_mm: [w, h] of the material's repeat; pitch_mm: [w, h] of one
      # tile plus joint (used to centre a tile); cells: the repeat's tile
      # outlines in mm (picture coordinates, y down).
      def initialize(model, module_mm:, pitch_mm:, cells: [])
        @model = model
        @module_in = module_mm.map { |v| v.to_f / MM_PER_INCH }
        @pitch_in = pitch_mm.map { |v| v.to_f / MM_PER_INCH }
        @cells_in = cells.map { |cell| cell.map { |x, y| [x.to_f / MM_PER_INCH, y.to_f / MM_PER_INCH] } }
      end

      # Paints and lines up the faces. origin: 'corner', 'centre' or
      # 'point' (picked: a model point [x, y, z]). Returns the number of
      # faces done and joint lines drawn.
      def apply(material, faces, origin: 'corner', picked: nil, lines: false, name: 'Setting out')
        group = nil
        count = 0
        faces.each do |face|
          frame = frame_for(face, origin, picked)
          face.material = material
          face.position_material(material, uv_points(frame), true)
          next unless lines

          group ||= new_group(name)
          count += draw_lines(group, face, frame)
        end
        { faces: faces.size, lines: count }
      end

      private

      Frame = Struct.new(:anchor, :x, :y, :origin, :outer, :holes, :normal)

      def frame_for(face, mode, picked)
        normal = SettingOut.unit(face.normal.to_a)
        x, y = SettingOut.axes(normal)
        outer3d = face.outer_loop.vertices.map { |v| v.position.to_a }
        anchor = outer3d.first
        outer = SettingOut.to_2d(outer3d, anchor, x, y)
        holes = holes_2d(face, anchor, x, y)
        picked2d = picked && SettingOut.to_2d([picked.to_a], anchor, x, y).first
        origin = SettingOut.origin(outer, mode, @pitch_in, picked2d)
        Frame.new(anchor, x, y, origin, outer, holes, normal)
      end

      def holes_2d(face, anchor, xaxis, yaxis)
        face.loops.reject { |l| l == face.outer_loop }.map do |l|
          SettingOut.to_2d(l.vertices.map { |v| v.position.to_a }, anchor, xaxis, yaxis)
        end
      end

      # Texture (0, 0) at the grid origin; one texture width along x.
      def uv_points(frame)
        o3 = SettingOut.to_3d(frame.origin, frame.anchor, frame.x, frame.y)
        x3 = SettingOut.add(o3, SettingOut.scale(frame.x, @module_in[0]))
        [o3, [0, 0, 0], x3, [1, 0, 0]]
      end

      def new_group(name)
        group = @model.active_entities.add_group
        group.name = name if group.respond_to?(:name=)
        if @model.respond_to?(:layers)
          tag = @model.layers[TAG] || @model.layers.add(TAG)
          group.layer = tag if group.respond_to?(:layer=)
        end
        group
      end

      def draw_lines(group, face, frame)
        segs = SettingOut.segments(@cells_in, @module_in, frame.origin, frame.outer, frame.holes)
        lift = SettingOut.scale(frame.normal, LIFT_IN)
        segs.each do |a, b|
          p1 = SettingOut.add(SettingOut.to_3d(a, frame.anchor, frame.x, frame.y), lift)
          p2 = SettingOut.add(SettingOut.to_3d(b, frame.anchor, frame.x, frame.y), lift)
          group.entities.add_line(p1, p2)
        end
        segs.size
      rescue ArgumentError => e
        raise OperationError, "#{e.message} (#{face.respond_to?(:area) ? 'large face' : 'face'})"
      end
    end
  end
end
