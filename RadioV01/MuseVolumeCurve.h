#pragma once

#include <stdint.h>
#include <limits.h>

namespace muse_volume {

// USB Audio Class volume values use signed Q8.8 dB units. The ES8388 DAC
// attenuation registers use half-dB steps, so all local levels are snapped to
// the same grid that is advertised to the USB host.
inline constexpr int16_t kMinDbQ8 = -80 * 256;
inline constexpr int16_t kMaxDbQ8 = 0;
inline constexpr int16_t kResolutionDbQ8 = 128;
inline constexpr int16_t kSilenceDbQ8 = INT16_MIN;
inline constexpr uint8_t kLocalMaxLevel = 31;
inline constexpr int32_t kRangeHalfDbSteps =
    (kMaxDbQ8 - kMinDbQ8) / kResolutionDbQ8;

constexpr bool isSilenceDbQ8(int32_t volumeDbQ8)
{
  return volumeDbQ8 == kSilenceDbQ8;
}

constexpr bool codecShouldMute(bool featureMute, int32_t volumeDbQ8)
{
  return featureMute || isSilenceDbQ8(volumeDbQ8);
}

// Preserve the UAC2 0x8000 silence sentinel and snap every audible value to
// the advertised/physical 0.5 dB grid.
constexpr int16_t normalizeDbQ8(int32_t volumeDbQ8)
{
  if (isSilenceDbQ8(volumeDbQ8)) return kSilenceDbQ8;
  const int32_t clamped = volumeDbQ8 < kMinDbQ8
                              ? kMinDbQ8
                              : (volumeDbQ8 > kMaxDbQ8 ? kMaxDbQ8
                                                       : volumeDbQ8);
  const int32_t attenuationSteps =
      (-clamped + (kResolutionDbQ8 / 2)) / kResolutionDbQ8;
  return static_cast<int16_t>(-attenuationSteps * kResolutionDbQ8);
}

// Level 0 is represented separately by the mute bit. Audible levels 1..31
// cover -80..0 dB as uniformly as the ES8388 0.5 dB grid permits.
constexpr int16_t localLevelToDbQ8(uint8_t level,
                                    uint8_t maxLevel = kLocalMaxLevel)
{
  if (maxLevel <= 1 || level <= 1) return kMinDbQ8;
  if (level >= maxLevel) return kMaxDbQ8;

  const int32_t intervals = static_cast<int32_t>(maxLevel) - 1;
  const int32_t halfDbSteps =
      ((static_cast<int32_t>(level) - 1) * kRangeHalfDbSteps +
       (intervals / 2)) /
      intervals;
  return static_cast<int16_t>(kMinDbQ8 +
                              halfDbSteps * kResolutionDbQ8);
}

constexpr uint8_t dbQ8ToLocalLevel(int32_t volumeDbQ8,
                                    uint8_t maxLevel = kLocalMaxLevel)
{
  if (isSilenceDbQ8(volumeDbQ8)) return 0;
  if (maxLevel <= 1) return 1;
  const int32_t clamped = normalizeDbQ8(volumeDbQ8);
  const int32_t range = kMaxDbQ8 - kMinDbQ8;
  const int32_t intervals = static_cast<int32_t>(maxLevel) - 1;
  return static_cast<uint8_t>(
      1 + ((clamped - kMinDbQ8) * intervals + (range / 2)) / range);
}

constexpr uint8_t dbQ8ToDacAttenuation(int32_t volumeDbQ8)
{
  if (isSilenceDbQ8(volumeDbQ8)) {
    return static_cast<uint8_t>(kRangeHalfDbSteps);
  }
  const int32_t clamped = normalizeDbQ8(volumeDbQ8);
  return static_cast<uint8_t>((-clamped + (kResolutionDbQ8 / 2)) /
                              kResolutionDbQ8);
}

static_assert(kRangeHalfDbSteps == 160);
static_assert(codecShouldMute(false, kSilenceDbQ8));
static_assert(codecShouldMute(true, -80 * 256));
static_assert(!codecShouldMute(false, -80 * 256));
static_assert(normalizeDbQ8(kSilenceDbQ8) == kSilenceDbQ8);
static_assert(normalizeDbQ8(-10 * 256 - 64) == -21 * 128); // -10.25 -> -10.5 dB
static_assert(localLevelToDbQ8(1) == -80 * 256);
static_assert(localLevelToDbQ8(31) == 0);
static_assert(localLevelToDbQ8(12) == -101 * 128); // -50.5 dB
static_assert(dbQ8ToLocalLevel(localLevelToDbQ8(12)) == 12);
static_assert(dbQ8ToDacAttenuation(-50 * 256) == 100);
static_assert(dbQ8ToDacAttenuation(-80 * 256) == 160);
static_assert(dbQ8ToDacAttenuation(kSilenceDbQ8) == 160);
static_assert(dbQ8ToDacAttenuation(0) == 0);
static_assert(dbQ8ToLocalLevel(kSilenceDbQ8) == 0);

} // namespace muse_volume
