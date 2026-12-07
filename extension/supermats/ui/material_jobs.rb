# frozen_string_literal: true

module SuperMats
  module UI
    # Long-running engine work per material, shown in the panel as a job
    # with progress and a Cancel button. Needs @busy (Hash), @engine,
    # @send, @logger and #changed in the including class.
    module MaterialJobs
      JOB_TIMEOUT_S = 900

      private

      def start_job(name)
        raise ArgumentError, "#{name} is already being processed" if @busy[name]

        @busy[name] = []
        @send.call('process:job', { name: name, state: 'running' })
      end

      # Engine request belonging to the job of `name`; the block gets the
      # result. Errors (and Cancel) end the job.
      # cleanup: a temporary file to delete once the engine is done with it.
      def engine_job(name, method, params, cleanup: nil)
        id = @engine.request(method, params, timeout: JOB_TIMEOUT_S,
                                             on_progress: progress_reporter(name)) do |result, error|
          delete_quietly(cleanup)
          next fail_job(name, error) if error
          next unless @busy[name] # another part of this job failed or was cancelled

          yield result
        rescue Materials::OperationError => e
          fail_job(name, e.message)
        end
        @busy[name] << id if @busy[name]
        id
      rescue StandardError
        fail_job(name, nil)
        raise
      end

      def progress_reporter(name)
        lambda do |fraction, message|
          @send.call('process:progress', { name: name, fraction: fraction, message: message })
        end
      end

      def cancel_job(name)
        ids = @busy[name]
        return unless ids

        ids.each { |id| @engine.cancel(id) }
        @busy.delete(name)
        @send.call('process:job', { name: name, state: 'cancelled', message: "Cancelled: #{name}" })
      end

      def finish_job(name, message)
        @busy.delete(name)
        @sources&.delete(name)
        changed
        @send.call('process:job', { name: name, state: 'done', message: message })
      end

      def fail_job(name, message)
        return unless @busy.delete(name)

        @logger.warn("Processing #{name} failed: #{message}") if message
        @send.call('process:job', { name: name, state: 'error', message: message || 'Processing failed' })
      end
    end
  end
end
