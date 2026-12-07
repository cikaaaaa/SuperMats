# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module UI
    # Handles 'supplier:*' messages: material pictures from a supplier's web
    # page, a PDF catalogue or a picture (screenshot, scan, photo). The engine
    # reads the page or file and finds the swatches; the chosen picture then
    # goes to the New material sheet, which adds it to the model or library.
    class SupplierController
      ACTIONS = %w[web web_many pick_pdf pick_image scan extract cancel].freeze
      PDF_FILTER = 'PDF catalogues|*.pdf||'
      WEB_TIMEOUT_S = 180
      MANY_TIMEOUT_S = 1800
      SCAN_TIMEOUT_S = 180
      ENLARGE = %w[none basic ai].freeze

      def initialize(send_to_ui:, logger:, engine:, settings:, cache_dir:, dialogs: nil, **_rest)
        @send = send_to_ui
        @logger = logger
        @engine = engine
        @settings = settings
        @out_dir = File.join(cache_dir, 'work')
        @dialogs = dialogs
        @busy = nil
      end

      def handle(type, payload)
        action = type.delete_prefix('supplier:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload || {})
      rescue ArgumentError, Engine::Bridge::EngineError => e
        @send.call('supplier:job', { state: 'error', message: e.message })
      end

      private

      def do_web(payload)
        url = payload['url'].to_s.strip
        raise ArgumentError, 'Paste the address of a supplier page' if url.empty?

        run('supplier.web', { url: url }, WEB_TIMEOUT_S, 'supplier:web')
      end

      def do_web_many(payload)
        links = Array(payload['links']).map(&:to_s).reject(&:empty?)
        raise ArgumentError, 'Tick at least one product' if links.empty?

        run('supplier.web_many', { links: links }, MANY_TIMEOUT_S, 'supplier:products')
      end

      def do_pick_pdf(_payload)
        path = @dialogs&.open_file('Open a PDF catalogue', PDF_FILTER)
        return unless path

        run('supplier.pdf', { src: path }, SCAN_TIMEOUT_S, 'supplier:pdf') { |result| result.merge('src' => path) }
      end

      def do_pick_image(_payload)
        path = @dialogs&.open_file('Import a picture, screenshot or scan', Materials::TextureIO::FILE_FILTER)
        return unless path

        @send.call('supplier:image', { src: path })
        scan_file(path, 0)
      end

      def do_scan(payload)
        src = payload['src'].to_s
        raise ArgumentError, 'Choose a file first' if src.empty?

        scan_file(src, payload['page'].to_i)
      end

      def scan_file(src, page)
        run('supplier.scan', { src: src, page: page }, SCAN_TIMEOUT_S, 'supplier:scan') do |result|
          result.merge('src' => src, 'page' => page)
        end
      end

      def do_extract(payload)
        src = payload['page_src'].to_s
        raise ArgumentError, 'Choose a swatch first' if src.empty?

        enlarge = ENLARGE.include?(payload['enlarge']) ? payload['enlarge'] : 'none'
        params = { src: src, box: payload['box'], corners: payload['corners'], enlarge: enlarge,
                   max_px: @settings.get('processing.max_texture_px') || 8192 }.compact
        run('supplier.extract', params, SCAN_TIMEOUT_S, 'supplier:extracted') do |result|
          result.merge('req' => payload['req'])
        end
      end

      def do_cancel(_payload)
        return unless @busy

        @engine.cancel(@busy) if @engine.respond_to?(:cancel)
      end

      # Runs one engine request at a time and reports progress to the sheet.
      def run(rpc, params, timeout, reply, &shape)
        raise ArgumentError, 'Still working on the last request' if @busy

        FileUtils.mkdir_p(@out_dir)
        @send.call('supplier:job', { state: 'running' })
        finished = false
        id = @engine.request(rpc, params.merge(out_dir: @out_dir), timeout: timeout,
                                                                   on_progress: method(:progress)) do |result, error|
          finished = true
          @busy = nil
          answer(rpc, reply, result, error, shape)
        end
        @busy = id unless finished
      end

      def answer(rpc, reply, result, error, shape)
        if error
          @logger.info("Supplier import: #{rpc} failed: #{error}")
          @send.call('supplier:job', { state: 'error', message: error })
        else
          @send.call('supplier:job', { state: 'done' })
          @send.call(reply, shape ? shape.call(result) : result)
        end
      end

      def progress(fraction, message)
        @send.call('supplier:progress', { fraction: fraction, message: message })
      end
    end
  end
end
