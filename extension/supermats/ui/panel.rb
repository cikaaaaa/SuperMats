# frozen_string_literal: true

require 'json'

module SuperMats
  module UI
    # The main SuperMats window (an HtmlDialog). One instance per session;
    # opening it again brings the existing window to the front.
    module Panel
      PREFERENCES_KEY = 'SuperMats_MainPanel'

      class << self
        def show
          if @dialog&.visible?
            @dialog.bring_to_front
            return
          end
          # A fresh dialog each time: a closed HtmlDialog loses its action
          # callbacks, so a reopened one could not talk to Ruby any more.
          @dialog = create_dialog
          @dialog.set_on_closed { @dialog = nil } if @dialog.respond_to?(:set_on_closed)
          @dialog.show
        end

        def visible?
          @dialog&.visible? || false
        end

        def toggle
          visible? ? @dialog.close : show
        end

        # Refreshes the material list soon (batched). Called by observers.
        def schedule_refresh(changed_material = nil)
          @thumbnails&.invalidate(changed_material)
          return unless visible? && @refresh_timer.nil?

          @refresh_timer = ::UI.start_timer(0.3, false) do
            @refresh_timer = nil
            @materials&.do_list
          end
        end

        # Tells the panel which materials the selection uses (batched).
        # With a material (picked with the Paint Bucket or eyedropper), that
        # material is highlighted instead.
        def schedule_selection(material = nil)
          return unless visible?

          @picked_material = material
          return unless @selection_timer.nil?

          @selection_timer = ::UI.start_timer(0.15, false) do
            @selection_timer = nil
            @materials&.do_selection(@picked_material)
            @picked_material = nil
          end
        end

        # Sends a message to the dialog (no-op when it is closed).
        def send_message(type, payload = {})
          return unless @dialog&.visible?

          json = JSON.generate(type: type, payload: payload)
          @dialog.execute_script("window.SuperMats && window.SuperMats.receive(#{json})")
        end

        private

        def controllers
          send_msg = method(:send_message)
          model = -> { Sketchup.active_model }
          common = { model_provider: model, send_to_ui: send_msg, logger: App.logger, engine: App.engine }
          work_dir = File.join(Core::Platform.cache_dir, 'work')
          {
            'process:' => ProcessingController.new(
              **common, settings: App.settings, cache_dir: Core::Platform.cache_dir,
                        on_change: -> { schedule_refresh }, dialogs: SketchUpDialogs
            ),
            'library:' => LibraryController.new(
              **common, library_dir: Core::Platform.library_dir, work_dir: work_dir, dialogs: SketchUpDialogs,
                        paint_tool: -> { Sketchup.send_action('selectPaintTool:') }
            ),
            'generate:' => GeneratorController.new(
              **common, settings: App.settings, cache_dir: Core::Platform.cache_dir,
                        library_dir: Core::Platform.library_dir, work_dir: work_dir, dialogs: SketchUpDialogs,
                        on_change: -> { schedule_refresh }
            ),
            'supplier:' => supplier_controller(common),
            'grout:' => grout_controller(common, work_dir)
          }
        end

        def grout_controller(common, work_dir)
          GroutController.new(**common, settings: App.settings, cache_dir: Core::Platform.cache_dir,
                                        library_dir: Core::Platform.library_dir, work_dir: work_dir,
                                        on_change: -> { schedule_refresh }, pick_point: PickPointTool.method(:start))
        end

        def supplier_controller(common)
          SupplierController.new(**common, settings: App.settings, cache_dir: Core::Platform.cache_dir,
                                           dialogs: SketchUpDialogs)
        end

        def create_dialog
          dialog = ::UI::HtmlDialog.new(
            dialog_title: SuperMats::PLUGIN_NAME,
            preferences_key: PREFERENCES_KEY,
            scrollable: true,
            resizable: true,
            width: 420,
            height: 640,
            min_width: 320,
            min_height: 400,
            style: ::UI::HtmlDialog::STYLE_DIALOG
          )
          dialog.set_file(File.join(SuperMats::PLUGIN_ROOT, 'html', 'index.html'))
          @thumbnails ||= Materials::Thumbnails.new(Core::Platform.cache_dir)
          @materials = MaterialsController.new(
            model_provider: -> { Sketchup.active_model },
            send_to_ui: method(:send_message), logger: App.logger,
            thumbnails: @thumbnails, dialogs: SketchUpDialogs
          )
          router = Router.new(settings: App.settings, logger: App.logger, engine: App.engine,
                              send_to_ui: method(:send_message), materials: @materials,
                              controllers: controllers)
          dialog.add_action_callback('message') { |_ctx, json| router.handle_json(json) }
          dialog.add_action_callback('openLogFolder') { |_ctx| Commands.open_folder(Core::Platform.log_dir) }
          dialog
        end
      end
    end
  end
end
