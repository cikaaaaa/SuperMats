# frozen_string_literal: true

module SuperMats
  module UI
    # Length text typed in the panel.
    module Lengths
      MM_PER_INCH = 25.4

      # Accepts SketchUp length text in the model's units ("1000mm", "1m",
      # "3'"). Returns inches.
      def self.parse(text)
        text = text.to_s.strip
        raise ArgumentError, 'Enter a width, for example 1000mm' if text.empty?

        value = text.respond_to?(:to_l) ? text.to_l.to_f : Float(text)
        raise ArgumentError, 'The width must be greater than zero' unless value.positive?

        value
      rescue ArgumentError => e
        raise e if e.message.start_with?('Enter', 'The width')

        raise ArgumentError, "'#{text}' is not a valid length"
      end

      def self.parse_mm(text)
        parse(text) * MM_PER_INCH
      end
    end
  end
end
