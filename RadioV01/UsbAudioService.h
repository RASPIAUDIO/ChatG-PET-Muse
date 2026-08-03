#pragma once

#include <Arduino.h>
#include <Audio.h>

enum class UsbAudioEvent : uint8_t {
  Ready,
  Active,
  Inactive,
  Volume,
  Mute
};

// Volume event values are signed Q8.8 dB; other event values remain small
// non-negative integers.
using UsbAudioEventHandler = void (*)(UsbAudioEvent event, int32_t value, const char* text);

void usbAudioBegin(Audio& audio, UsbAudioEventHandler handler);
void usbAudioStartUsbDebugOnly();
bool usbAudioActive();
uint32_t usbAudioBufferedMs();
bool usbAudioBufferHealthy();
const char* usbAudioDeviceName();
void usbAudioSetLocalVolumeDbQ8(int16_t volumeDbQ8);
void usbAudioSetLocalMute(bool muted);
void usbAudioSendHostVolumeDelta(int8_t steps);
void usbAudioSendHostMuteToggle();
bool usbAudioSendHostShortcut(uint8_t modifiers, uint8_t keycode);
bool usbAudioSetHostShortcutState(uint8_t modifiers, uint8_t keycode, bool pressed);
void usbAudioSetMicNoiseGate(bool enabled);
void usbAudioSetMicNoiseGateThresholds(uint16_t openThreshold, uint16_t closeThreshold);
bool usbAudioMicNoiseGateEnabled();
