# frozen_string_literal: true

require 'testup/testcase'

module SuperMats
  module Tests
    # Runs against a fresh model inside SketchUp.
    class TC_SuperMats_Materials < TestUp::TestCase
      def setup
        start_with_empty_model
        @model = Sketchup.active_model
        @a = @model.materials.add('SM Test A')
        @b = @model.materials.add('SM Test B')
        face = @model.entities.add_face([0, 0, 0], [10, 0, 0], [10, 10, 0])
        face.material = @a
        group = @model.entities.add_group
        group.entities.add_face([0, 0, 5], [10, 0, 5], [10, 10, 5]).back_material = @b
        @manager = SuperMats::Materials::Manager.new(@model)
      end

      def test_scan_counts_uses
        info = SuperMats::Materials::Scanner.new(@model).scan
        assert_equal(1, info.find { |i| i[:name] == 'SM Test A' }[:uses])
        assert_equal(1, info.find { |i| i[:name] == 'SM Test B' }[:uses])
      end

      def test_merge_is_one_undo_step
        @manager.merge(['SM Test B'], 'SM Test A')
        assert_nil(@model.materials['SM Test B'])
        Sketchup.undo
        refute_nil(@model.materials['SM Test B'])
      end

      def test_rename_and_select
        @manager.rename('SM Test A', 'SM Renamed')
        assert_equal(1, @manager.select_users('SM Renamed'))
      end
    end
  end
end
