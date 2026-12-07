# frozen_string_literal: true

# rubocop:disable Naming/MethodName -- SketchUp observer callback names

module SuperMats
  module Materials
    # Keeps the panel's material list current. Changes are batched: many
    # events in a row (e.g. painting) cause one refresh shortly after.
    class ModelObserver < Sketchup::MaterialsObserver
      def onMaterialAdd(_materials, _material) = UI::Panel.schedule_refresh
      def onMaterialRemove(_materials, _material) = UI::Panel.schedule_refresh
      def onMaterialChange(_materials, material) = UI::Panel.schedule_refresh(material)
      def onMaterialRefChange(_materials, _material) = UI::Panel.schedule_refresh
    end

    # Re-attaches to each new or opened model.
    class AppObserver < Sketchup::AppObserver
      def onNewModel(model) = Observers.attach(model)
      def onOpenModel(model) = Observers.attach(model)
      def onActivateModel(model) = Observers.attach(model)
      # Stop the engine so no process keeps the extension's files locked
      # (that would block reinstalling or updating SuperMats).
      def onQuit = App.engine&.stop
    end

    module Observers
      class << self
        def install
          return if @installed

          Sketchup.add_observer(AppObserver.new)
          attach(Sketchup.active_model)
          @installed = true
        end

        def attach(model)
          return unless model

          @observer ||= ModelObserver.new
          model.materials.remove_observer(@observer)
          model.materials.add_observer(@observer)
          UI::Panel.schedule_refresh
        end
      end
    end
  end
end

# rubocop:enable Naming/MethodName
