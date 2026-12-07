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
      # The user picked a material (Paint Bucket, eyedropper, Materials window).
      def onMaterialSetCurrent(_materials, material) = UI::Panel.schedule_selection(material)
    end

    # Highlights the materials of what the user selects in the model.
    class SelectionWatcher < Sketchup::SelectionObserver
      def onSelectionBulkChange(_selection) = UI::Panel.schedule_selection
      def onSelectionCleared(_selection) = UI::Panel.schedule_selection
      def onSelectionAdded(_selection, _entity) = UI::Panel.schedule_selection
      def onSelectionRemoved(_selection, _entity) = UI::Panel.schedule_selection
    end

    # Re-attaches to each new or opened model.
    class AppObserver < Sketchup::AppObserver
      def onNewModel(model) = Observers.attach(model)
      def onOpenModel(model) = Observers.attach(model)
      def onActivateModel(model) = Observers.attach(model)
      # Stop the engine so no process keeps the extension's files locked
      # (that would block reinstalling or updating SuperMats).
      def onQuit = App.engine&.stop(wait: true)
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
          attach_selection(model)
          UI::Panel.schedule_refresh
        end

        def attach_selection(model)
          return unless model.respond_to?(:selection)

          @selection_watcher ||= SelectionWatcher.new
          model.selection.remove_observer(@selection_watcher)
          model.selection.add_observer(@selection_watcher)
        end
      end
    end
  end
end

# rubocop:enable Naming/MethodName
