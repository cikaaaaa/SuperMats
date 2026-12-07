# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module UI
    # Handles 'library:*' messages. The engine keeps the library database
    # and files; SketchUp exports materials into it and creates materials
    # from it.
    class LibraryController
      ACTIONS = %w[list save apply update delete import_folder].freeze
      EDITABLE = %w[name category tags favorite width_mm].freeze
      IMPORT_TIMEOUT_S = 900

      def initialize(model_provider:, send_to_ui:, logger:, engine:, library_dir:, work_dir:,
                     dialogs: nil, paint_tool: nil)
        @model_provider = model_provider
        @send = send_to_ui
        @logger = logger
        @engine = engine
        @root = library_dir
        @work_dir = work_dir
        @dialogs = dialogs
        @paint_tool = paint_tool
        @filter = {}
      end

      def handle(type, payload)
        action = type.delete_prefix('library:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload)
      rescue Materials::OperationError, ArgumentError, Engine::Bridge::EngineError => e
        @send.call('app:error', { message: e.message })
      end

      private

      def library_io
        model = @model_provider.call
        raise ArgumentError, 'No model is open' unless model

        Materials::LibraryIO.new(model, Materials::Manager.new(model, logger: @logger), work_dir: @work_dir)
      end

      # Engine request whose errors are shown in the panel.
      def call(method, params, timeout: nil)
        @engine.request(method, params.merge(root: @root), timeout: timeout) do |result, error|
          next @send.call('app:error', { message: error }) if error

          yield result
        rescue Materials::OperationError, ArgumentError => e
          @send.call('app:error', { message: e.message })
        end
      end

      def do_list(payload = nil)
        @filter = payload.slice('query', 'category', 'favorites', 'sort') if payload
        call('library.list', @filter) do |result|
          items = result['items'].map { |item| for_panel(item) }
          @send.call('library:data', { items: items, categories: result['categories'], total: result['total'] })
        end
      end

      def for_panel(item)
        thumb = item['thumb'] && Materials::Thumbnails.file_url(item['thumb'])
        item.slice('id', 'name', 'category', 'tags', 'favorite', 'color', 'alpha', 'width_mm', 'height_mm',
                   'px_w', 'px_h').merge('thumb' => thumb, 'textured' => !item['texture'].nil?,
                                         'pbr' => !item['maps'].to_h.empty?)
      end

      def do_save(payload)
        names = Array(payload['names'])
        raise ArgumentError, 'Choose at least one material to save' if names.empty?

        io = library_io
        exported = names.map { |n| io.export_item(n) }
        outcome = { saved: 0, failed: [] }
        labels = { category: payload['category'].to_s, tags: payload['tags'].to_s }
        exported.each { |item| save_item(item.merge(labels), outcome, exported.size) }
      end

      def save_item(item, outcome, total)
        work_dir = item.delete(:work_dir)
        @engine.request('library.add', { root: @root, item: item }) do |_result, error|
          FileUtils.rm_rf(work_dir) if work_dir
          error ? outcome[:failed] << "#{item[:name]}: #{error}" : outcome[:saved] += 1
          save_finished(outcome) if outcome[:saved] + outcome[:failed].size == total
        end
      end

      def save_finished(outcome)
        outcome[:failed].each { |f| @logger.warn("Library save failed: #{f}") }
        message = "Saved #{outcome[:saved]} material(s) to the library"
        message += ". Not saved: #{outcome[:failed].join('; ')}" unless outcome[:failed].empty?
        done(message)
      end

      def do_apply(payload)
        paint = payload['paint'] ? true : false
        call('library.get', { id: payload['id'] }) do |item|
          material = library_io.import_item(item, paint_selection: paint)
          @send.call('materials:done', { message: apply_message(material, paint) })
          @paint_tool&.call unless paint
        end
      end

      def apply_message(material, paint)
        return "Painted the selection with #{material.display_name}" if paint

        "#{material.display_name} is ready: click faces to paint"
      end

      def do_update(payload)
        changes = (payload['changes'] || {}).slice(*EDITABLE)
        call('library.update', { id: payload['id'], changes: changes }) { |_r| do_list }
      end

      def do_delete(payload)
        call('library.delete', { id: payload['id'] }) { |_r| done('Removed from the library') }
      end

      def do_import_folder(payload)
        raise ArgumentError, 'Folder dialogs are not available' unless @dialogs

        width_mm = Lengths.parse_mm(payload['width'].to_s.empty? ? '1000mm' : payload['width'])
        folder = @dialogs.choose_folder('Import a folder of textures into the library')
        return unless folder

        @send.call('library:busy', { message: 'Importing textures…' })
        params = { folder: folder, category: payload['category'].to_s, tags: payload['tags'].to_s,
                   width_mm: width_mm, recursive: payload['recursive'] ? true : false }
        call('library.import_folder', params, timeout: IMPORT_TIMEOUT_S) do |result|
          done(import_message(result))
        end
      end

      def import_message(result)
        text = "Imported #{result['added']} material(s)"
        text += ", #{result['skipped']} already in the library" if result['skipped'].to_i.positive?
        text += ", #{result['failed'].size} could not be read" unless result['failed'].to_a.empty?
        text
      end

      def done(message)
        @send.call('library:done', { message: message })
        do_list
      end
    end
  end
end
