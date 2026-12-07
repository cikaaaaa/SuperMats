# frozen_string_literal: true

module SuperMats
  # Single place that answers "is this feature allowed?".
  # The MVP allows everything. A real licence backend (Extension Warehouse
  # licensing or a licence server) plugs in here later without touching
  # feature modules.
  module Licensing
    TIERS = {
      material_manager: :free,
      texture_io: :free,
      basic_processing: :free,
      library: :free,
      seamless: :pro,
      randomization: :pro,
      pbr_generation: :pro,
      advanced_upscaling: :pro,
      supplier_extraction: :pro,
      cloud_ai: :cloud
    }.freeze

    class << self
      def tier_of(feature)
        TIERS.fetch(feature) { raise ArgumentError, "Unknown feature: #{feature}" }
      end

      def allowed?(feature)
        tier_of(feature)
        true # MVP: everything unlocked.
      end
    end
  end
end
