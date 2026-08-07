/*
 * SPDX-FileCopyrightText: 2024 Espressif Systems (Shanghai) CO LTD
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef esp_err_t (*uac_output_cb_t)(uint8_t *buf, size_t len, void *cb_ctx);
typedef esp_err_t (*uac_input_cb_t)(uint8_t *buf, size_t len, size_t *bytes_read, void *cb_ctx);
typedef void (*uac_set_mute_cb_t)(uint32_t mute, void *cb_ctx);
/** Speaker volume received from the host, in signed Q8.8 dB units. */
typedef void (*uac_set_volume_cb_t)(int16_t volume_db_q8, void *cb_ctx);

/** Speaker feature-unit range, in signed Q8.8 dB units. */
#define UAC_SPEAKER_VOLUME_MIN_DB_Q8 (-80 * 256)
#define UAC_SPEAKER_VOLUME_MAX_DB_Q8 0
#define UAC_SPEAKER_VOLUME_RES_DB_Q8 128
#define UAC_VOLUME_SILENCE_DB_Q8 INT16_MIN

/**
 * @brief USB UAC Device Config
 *
 */
typedef struct  {
    bool skip_tinyusb_init;                      /*!< if true, the Tinyusb and usb phy will not be initialized */
    uac_output_cb_t output_cb;                   /*!< callback function for UAC data output, if NULL, output will be disabled */
    uac_input_cb_t input_cb;                     /*!< callback function for UAC data input, if NULL, input will be disabled */
    uac_set_mute_cb_t set_mute_cb;               /*!< callback function for set mute, if NULL, the set mute request will be ignored */
    uac_set_volume_cb_t set_volume_cb;           /*!< callback function for set volume, if NULL, the set volume request will be ignored */
    int16_t initial_speaker_volume_db_q8;         /*!< initial speaker volume in signed Q8.8 dB, including 0x8000 silence */
    bool initial_speaker_mute;                    /*!< initial speaker feature-unit mute state */
    void *cb_ctx;                                /*!< callback context, for user specific usage */
#if CONFIG_USB_DEVICE_UAC_AS_PART
    int spk_itf_num;                             /*!< If CONFIG_USB_DEVICE_UAC_AS_PART is enabled, you need to provide the speaker interface number */
    int mic_itf_num;                             /*!< If CONFIG_USB_DEVICE_UAC_AS_PART is enabled, you need to provide the mic interface number */
#endif
} uac_device_config_t;

/**
 * @brief Initialize the USB Audio Class (UAC) device.
 *
 * @param config Pointer to the UAC device configuration structure.
 * @return
 *       - ESP_OK on success
 *       - ESP_FAIL on failure
 */
esp_err_t uac_device_init(uac_device_config_t *config);

/**
 * @brief Update the speaker feature-unit volume exposed to the USB host.
 *
 * This updates the value returned by UAC GET_CUR without touching PCM samples.
 * The hardware/application is still responsible for applying the actual gain.
 *
 * @param volume_db_q8 Volume in signed Q8.8 dB units. Audible values outside
 *        the advertised -80..0 dB range are clamped and snapped to 0.5 dB;
 *        0x8000 is preserved as the UAC2 silence value.
 * @return ESP_OK on success.
 */
esp_err_t uac_device_set_volume_db_q8(int16_t volume_db_q8);

/**
 * @brief Update the speaker feature-unit mute state exposed to the USB host.
 *
 * @param mute true to mute, false to unmute.
 * @return ESP_OK on success.
 */
esp_err_t uac_device_set_mute_state(bool mute);

/**
 * @brief Send one HID consumer-control key press to the USB host.
 *
 * This is used for host-visible media keys such as volume up/down and mute.
 * It does not change PCM samples or codec gain.
 *
 * @param usage HID consumer usage, for example 0x00E9 volume increment.
 * @return ESP_OK on success.
 */
esp_err_t uac_device_send_hid_consumer_control(uint16_t usage);

/**
 * @brief Send one standard keyboard shortcut to the USB host.
 *
 * @param modifiers HID keyboard modifier bitmap.
 * @param keycode HID keyboard usage for the non-modifier key.
 * @return ESP_OK on success.
 */
esp_err_t uac_device_send_hid_keyboard(uint8_t modifiers, uint8_t keycode);

/**
 * @brief Set the pressed state of one standard keyboard shortcut.
 *
 * Unlike uac_device_send_hid_keyboard(), this function does not synthesize the
 * opposite edge. It is intended for controls such as push-to-talk where the
 * USB key must remain held until the physical button is released.
 *
 * @param modifiers HID keyboard modifier bitmap.
 * @param keycode HID keyboard usage for the non-modifier key.
 * @param pressed true to press and hold, false to release all keyboard keys.
 * @return ESP_OK on success.
 */
esp_err_t uac_device_set_hid_keyboard(uint8_t modifiers, uint8_t keycode, bool pressed);

/**
 * @brief Write diagnostic bytes to the optional USB CDC debug interface.
 *
 * This is non-blocking: it writes only what TinyUSB can currently accept.
 *
 * @param data Bytes to write.
 * @param len Number of bytes to write.
 * @param written Optional number of bytes accepted by TinyUSB.
 * @return ESP_OK when at least one byte was queued, ESP_ERR_INVALID_STATE if
 *         CDC is unavailable/not connected, ESP_ERR_TIMEOUT if no TX space.
 */
esp_err_t uac_device_debug_cdc_write(const uint8_t *data, size_t len, size_t *written);

/**
 * @brief Return true when the optional CDC debug interface is connected.
 */
bool uac_device_debug_cdc_connected(void);

#ifdef __cplusplus
}
#endif
