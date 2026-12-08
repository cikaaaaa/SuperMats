# frozen_string_literal: true

module SuperMats
  module UI
    # A one-click tool: the user clicks a point in the model (with
    # inference, so corners and midpoints snap), the block gets it, and the
    # previous tool comes back. Esc gives nil.
    class PickPointTool
      def self.start(&)
        Sketchup.active_model.select_tool(new(&))
      end

      def initialize(&on_pick)
        @on_pick = on_pick
      end

      def activate
        @ip = Sketchup::InputPoint.new
        Sketchup.set_status_text('SuperMats: click where the tile grid should start (Esc to cancel)')
      end

      def onMouseMove(_flags, xpos, ypos, view) # rubocop:disable Naming/MethodName
        @ip.pick(view, xpos, ypos)
        view.tooltip = @ip.tooltip if @ip.valid?
        view.invalidate
      end

      def deactivate(view)
        view.invalidate
      end

      def suspend(view)
        view.invalidate
      end

      def getExtents # rubocop:disable Naming/MethodName
        bounds = Geom::BoundingBox.new
        bounds.add(@ip.position) if @ip&.valid?
        bounds
      end

      def draw(view)
        @ip.draw(view) if @ip&.display?
      end

      def onLButtonDown(_flags, xpos, ypos, view) # rubocop:disable Naming/MethodName
        @ip.pick(view, xpos, ypos)
        finish(@ip.valid? ? @ip.position : nil)
      end

      def onCancel(_reason, _view) # rubocop:disable Naming/MethodName
        finish(nil)
      end

      private

      def finish(point)
        callback = @on_pick
        @on_pick = nil
        Sketchup.active_model.select_tool(nil)
        callback&.call(point)
      end
    end
  end
end
