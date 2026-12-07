# frozen_string_literal: true

module SuperMats
  module Core
    # SketchUp and Ruby version checks, and feature flags that depend on them.
    module VersionInfo
      MIN_SKETCHUP = 24 # SketchUp 2024

      # Feature => first SketchUp major version that supports it.
      FEATURES = {
        pbr_materials: 25,      # Material#normal_texture=, #roughness_texture= ...
        pbr_normal_toggle: 25,  # Material#normal_enabled= (2025.0.2)
        material_duplicate: 26  # Material#duplicate (2026.2)
      }.freeze

      class << self
        # Major version as used by the API: 24 for SketchUp 2024.
        def sketchup_major
          return @override if @override
          return 0 unless defined?(Sketchup) && Sketchup.respond_to?(:version)

          Sketchup.version.to_i
        end

        def sketchup_year
          2000 + sketchup_major
        end

        def supported?
          sketchup_major >= MIN_SKETCHUP
        end

        def supports?(feature)
          first = FEATURES.fetch(feature) { raise ArgumentError, "Unknown feature: #{feature}" }
          sketchup_major >= first
        end

        def summary
          "SketchUp #{sketchup_year}, Ruby #{RUBY_VERSION}, #{RUBY_PLATFORM}"
        end

        # For tests only.
        def override_major(major)
          @override = major
        end
      end
    end
  end
end
