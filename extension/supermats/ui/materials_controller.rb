# frozen_string_literal: true

module SuperMats
  module UI
    # Handles 'materials:*' messages from the panel.
    #
    # model_provider: callable returning the current model.
    # dialogs: object with #open_file(title, filter) and #choose_folder(title),
    #          returning a path or nil (cancelled). Inside SketchUp these are
    #          SketchUp's own file dialogs.
    class MaterialsController
      def initialize(model_provider:, send_to_ui:, logger:, thumbnails: nil, dialogs: nil)
        @model_provider = model_provider
        @send = send_to_ui
        @logger = logger
        @thumbnails = thumbnails
        @dialogs = dialogs
      end

      def handle(type, payload)
        action = type.delete_prefix('materials:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload)
      rescue Materials::OperationError, ArgumentError => e
        @send.call('app:error', { message: e.message })
      end

      ACTIONS = %w[list rename duplicate merge purge select set_size import replace export selection].freeze

      # Sends the material list (also used by the model observers).
      def do_list(_payload = {})
        model = @model_provider.call
        return @send.call('materials:data', { items: [], duplicates: [] }) unless model

        items = Materials::Scanner.new(model, thumbnails: @thumbnails).scan
        duplicates = Materials::Scanner.duplicate_groups(items)
        @send.call('materials:data', { items: items, duplicates: duplicates,
                                       pbr_supported: Core::VersionInfo.supports?(:pbr_materials) })
      end

      # Sends the names of the materials used by the current selection (or
      # the one material the user just picked) so the panel highlights them.
      def do_selection(material = nil)
        model = @model_provider.call
        return unless model

        if material
          @send.call('materials:picked', { names: [material.name], source: 'current' })
        else
          names = Materials::Scanner.materials_of(model.selection).map(&:name)
          @send.call('materials:picked', { names: names, source: 'selection' })
        end
      end

      private

      def manager
        Materials::Manager.new(@model_provider.call, logger: @logger)
      end

      def texture_io
        mgr = manager
        Materials::TextureIO.new(@model_provider.call, mgr)
      end

      def done(message)
        @thumbnails&.invalidate
        @send.call('materials:done', { message: message })
        do_list
      end

      def do_rename(payload)
        material = manager.rename(payload['name'], payload['new_name'])
        done("Renamed to #{material.name}")
      end

      def do_duplicate(payload)
        copy = manager.duplicate(payload['name'])
        done("Created #{copy.name}")
      end

      def do_merge(payload)
        result = manager.merge(payload['sources'], payload['target'])
        done("Merged #{result[:merged]} material(s) into #{result[:target]} (#{result[:replaced]} uses updated)")
      end

      def do_purge(_payload)
        removed = manager.purge_unused
        done(removed.zero? ? 'No unused materials' : "Removed #{removed} unused material(s)")
      end

      def do_select(payload)
        count = manager.select_users(payload['name'])
        @send.call('materials:done', { message: "Selected #{count} item(s) using #{payload['name']}" })
      end

      def do_set_size(payload)
        width = parse_length(payload['width'])
        manager.set_texture_size(payload['name'], width)
        done("Texture size updated for #{payload['name']}")
      end

      def do_import(_payload)
        path = pick_file('Import texture as new material')
        return unless path

        material = texture_io.import(path)
        done("Imported #{material.name}")
      end

      def do_replace(payload)
        path = pick_file("Replace texture of #{payload['name']}")
        return unless path

        texture_io.replace(payload['name'], path)
        done("Texture replaced for #{payload['name']}")
      end

      def do_export(payload)
        names = Array(payload['names'])
        raise ArgumentError, 'Choose at least one material to export' if names.empty?

        folder = @dialogs&.choose_folder('Export textures to folder')
        return unless folder

        io = texture_io
        written = names.filter_map do |n|
          io.export(n, folder)
        rescue Materials::OperationError => e
          @logger.warn(e.message)
          nil
        end
        @send.call('materials:done', { message: "Exported #{written.size} of #{names.size} texture(s) to #{folder}" })
      end

      def pick_file(title)
        raise ArgumentError, 'File dialogs are not available' unless @dialogs

        @dialogs.open_file(title, Materials::TextureIO::FILE_FILTER)
      end

      def parse_length(text)
        Lengths.parse(text)
      end
    end

    # SketchUp's own file dialogs.
    module SketchUpDialogs
      def self.open_file(title, filter)
        ::UI.openpanel(title, '', filter)
      end

      def self.choose_folder(title)
        ::UI.select_directory(title: title)
      end

      # Save dialog; returns the chosen path or nil.
      def self.save_file(title, file_name)
        ::UI.savepanel(title, '', file_name)
      end
    end
  end
end
