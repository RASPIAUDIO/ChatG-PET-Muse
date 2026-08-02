/*
 * The MIT License (MIT)
 *
 * Copyright (c) 2019 Ha Thach (tinyusb.org)
 * Copyright (c) 2020 Jerzy Kasenbreg
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
 * THE SOFTWARE.
 *
 */

#include "tusb.h"
#include "uac_descriptors.h"
#include <stdbool.h>

#ifndef ENABLE_USB_DISPLAY
#define ENABLE_USB_DISPLAY 0
#endif

#ifndef ENABLE_USB_DEBUG_CDC
#define ENABLE_USB_DEBUG_CDC 0
#endif

#ifndef ENABLE_USB_HID
#define ENABLE_USB_HID 1
#endif

#if ENABLE_USB_DISPLAY
#define USB_DISPLAY_PID              0x2986
#define USB_DISPLAY_VENDOR_STR       "esp32s3udisp0_R320x240_Ejpg4_Fps10_Bl64"
#define USB_DISPLAY_DISABLED_STR     "Muse Radio display disabled"
#define USB_DISPLAY_PRODUCT_STR      "Muse Radio"
#define USB_DISPLAY_SERIAL_STR       "MuseRadioDisplayM10"

__attribute__((weak)) bool muse_usb_display_profile_enabled(void)
{
    return true;
}
#endif

#define REPORT_ID_CONSUMER_CONTROL   1
#define REPORT_ID_KEYBOARD           2

//--------------------------------------------------------------------+
// Device Descriptors
//--------------------------------------------------------------------+
tusb_desc_device_t const desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = 0x0200,

    // Use Interface Association Descriptor (IAD) for CDC
    // As required by USB Specs IAD's subclass must be common class (2) and protocol must be IAD (1)
    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,

    .idVendor           = CONFIG_UAC_TUSB_VID,
#if ENABLE_USB_DISPLAY
    .idProduct          = USB_DISPLAY_PID,
#else
    .idProduct          = CONFIG_UAC_TUSB_PID,
#endif
    .bcdDevice          = 0x0106,

    .iManufacturer      = 0x01,
    .iProduct           = 0x02,
    .iSerialNumber      = 0x03,

    .bNumConfigurations = 0x01
};

// Invoked when received GET DEVICE DESCRIPTOR
// Application return pointer to descriptor
uint8_t const *tud_descriptor_device_cb(void)
{
#if ENABLE_USB_DISPLAY
    static tusb_desc_device_t runtime_desc;
    runtime_desc = desc_device;
    runtime_desc.idProduct = muse_usb_display_profile_enabled() ? USB_DISPLAY_PID : CONFIG_UAC_TUSB_PID;
    return (uint8_t const *)&runtime_desc;
#else
    return (uint8_t const *)&desc_device;
#endif
}

//--------------------------------------------------------------------+
// Configuration Descriptor
//--------------------------------------------------------------------+
#if ENABLE_USB_DISPLAY && ENABLE_USB_DEBUG_CDC
#define MUSE_VENDOR_DESC_LEN (9 + 7)
#define MUSE_VENDOR_DESCRIPTOR(_itfnum, _stridx, _epnum, _epsize) \
    9, TUSB_DESC_INTERFACE, _itfnum, 0, 1, TUSB_CLASS_VENDOR_SPECIFIC, 0x00, 0x00, _stridx, \
    7, TUSB_DESC_ENDPOINT, _epnum, TUSB_XFER_BULK, U16_TO_U8S_LE(_epsize), 0
#else
#define MUSE_VENDOR_DESC_LEN TUD_VENDOR_DESC_LEN
#define MUSE_VENDOR_DESCRIPTOR(_itfnum, _stridx, _epnum, _epsize) \
    TUD_VENDOR_DESCRIPTOR(_itfnum, _stridx, _epnum, 0x80 | (_epnum), _epsize)
#endif

#define CONFIG_TOTAL_LEN        (TUD_CONFIG_DESC_LEN + \
                                  CFG_TUD_VENDOR * MUSE_VENDOR_DESC_LEN + \
                                  CFG_TUD_HID * TUD_HID_DESC_LEN + \
                                  CFG_TUD_CDC * TUD_CDC_DESC_LEN + \
                                  CFG_TUD_AUDIO * TUD_AUDIO_DEVICE_DESC_LEN)
#if ENABLE_USB_DISPLAY
#define EPNUM_VENDOR      0x01
#define EPNUM_AUDIO_OUT   0x02
#define EPNUM_AUDIO_FB    0x85
#if ENABLE_USB_DEBUG_CDC
#define EPNUM_AUDIO_IN    0x81
#define EPNUM_HID         0x82
#define EPNUM_CDC_NOTIF   0x83
#define EPNUM_CDC_OUT     0x03
#define EPNUM_CDC_IN      0x84
#else
#define EPNUM_AUDIO_IN    0x82
#define EPNUM_HID         0x83
#define EPNUM_CDC_NOTIF   0x84
#define EPNUM_CDC_OUT     0x03
#define EPNUM_CDC_IN      0x84
#endif
#define STR_INDEX_VENDOR  4
#define STR_INDEX_HID     5
#define STR_INDEX_CDC     (5 + ENABLE_USB_HID)
#define STR_INDEX_AUDIO   (STR_INDEX_CDC + ENABLE_USB_DEBUG_CDC)
#else
#if !ENABLE_USB_HID && !SPEAK_CHANNEL_NUM
// ESP32-S3 endpoint layout used by TinyUSB's official CDC + UAC2 example.
#define EPNUM_AUDIO_OUT   0x01
#define EPNUM_AUDIO_FB    0x81
#define EPNUM_AUDIO_IN    0x81
#define EPNUM_HID         0x82
#define EPNUM_CDC_NOTIF   0x83
#define EPNUM_CDC_OUT     0x04
#define EPNUM_CDC_IN      0x84
#else
#define EPNUM_AUDIO_OUT   0x01
#define EPNUM_AUDIO_FB    0x81
#define EPNUM_AUDIO_IN    0x82
#define EPNUM_HID         0x83
#define EPNUM_CDC_NOTIF   0x84
#define EPNUM_CDC_OUT     (ENABLE_USB_HID ? 0x02 : 0x03)
#define EPNUM_CDC_IN      0x85
#endif
#define STR_INDEX_HID     4
#define STR_INDEX_CDC     (4 + ENABLE_USB_HID)
#define STR_INDEX_AUDIO   (STR_INDEX_CDC + ENABLE_USB_DEBUG_CDC)
#endif

#if ENABLE_USB_HID
uint8_t const desc_hid_report[] = {
    TUD_HID_REPORT_DESC_CONSUMER(HID_REPORT_ID(REPORT_ID_CONSUMER_CONTROL)),
    TUD_HID_REPORT_DESC_KEYBOARD(HID_REPORT_ID(REPORT_ID_KEYBOARD))
};

uint8_t const *tud_hid_descriptor_report_cb(uint8_t instance)
{
    (void)instance;
    return desc_hid_report;
}
#endif

uint8_t const desc_configuration[] = {
    // Config number, interface count, string index, total length, attribute, power in mA
    TUD_CONFIG_DESCRIPTOR(1, ITF_NUM_TOTAL, 0, CONFIG_TOTAL_LEN, 0x00, 100),
#if ENABLE_USB_DISPLAY
    // The signed Windows display driver requires both vendor endpoints. The
    // Codex profile disables CDC so this still fits the ESP32-S3 TX FIFOs.
    MUSE_VENDOR_DESCRIPTOR(ITF_NUM_VENDOR, STR_INDEX_VENDOR, EPNUM_VENDOR, CFG_TUD_VENDOR_EPSIZE),
#endif
#if ENABLE_USB_HID
    // Interface number, string index, protocol, report descriptor length, EP In address, EP size, interval
    TUD_HID_DESCRIPTOR(ITF_NUM_HID, STR_INDEX_HID, HID_ITF_PROTOCOL_NONE, sizeof(desc_hid_report), EPNUM_HID, CFG_TUD_HID_EP_BUFSIZE, 5),
#endif
#if ENABLE_USB_DEBUG_CDC
    // Interface number, string index, EP notification address and size, EP data out, EP data in, EP size
    TUD_CDC_DESCRIPTOR(ITF_NUM_CDC, STR_INDEX_CDC, EPNUM_CDC_NOTIF, 8, EPNUM_CDC_OUT, EPNUM_CDC_IN, 64),
#endif
    // Interface number, string index, EP Out & EP In address, EP size
    TUD_AUDIO_DESCRIPTOR(ITF_NUM_AUDIO_CONTROL, STR_INDEX_AUDIO, EPNUM_AUDIO_OUT, EPNUM_AUDIO_IN, EPNUM_AUDIO_FB),
};

// Invoked when received GET CONFIGURATION DESCRIPTOR
// Application return pointer to descriptor
// Descriptor contents must exist long enough for transfer to complete
uint8_t const *tud_descriptor_configuration_cb(uint8_t index)
{
    (void)index; // for multiple configurations
    return desc_configuration;
}

//--------------------------------------------------------------------+
// String Descriptors
//--------------------------------------------------------------------+

// array of pointer to string descriptors
char const *string_desc_arr [] = {
    (const char[]) { 0x09, 0x04 },  // 0: is supported language is English (0x0409)
    CONFIG_UAC_TUSB_MANUFACTURER,       // 1: Manufacturer
#if ENABLE_USB_DISPLAY
    USB_DISPLAY_PRODUCT_STR,             // 2: Product
#else
    CONFIG_UAC_TUSB_PRODUCT,            // 2: Product
#endif
#if ENABLE_USB_DISPLAY
    USB_DISPLAY_SERIAL_STR,             // 3: Force a fresh Windows audio topology after descriptor changes
#else
    CONFIG_UAC_TUSB_SERIAL_NUM,         // 3: Serials, should use chip ID
#endif
#if ENABLE_USB_DISPLAY
    USB_DISPLAY_VENDOR_STR,             // 4: USB display vendor Interface
#endif
#if ENABLE_USB_HID
    "media keys",                       // 5: HID consumer controls
#endif
#if ENABLE_USB_DEBUG_CDC
    "Muse Radio Debug",                 // 6: CDC debug console
#endif
    "Muse Radio",                       // UAC control interface
#if SPEAK_CHANNEL_NUM
    "Muse Radio",                  // Speaker streaming interface
#endif
#if MIC_CHANNEL_NUM
    "Muse Radio",                  // Microphone streaming interface
#endif
};

#if ENABLE_USB_HID
uint16_t tud_hid_get_report_cb(uint8_t instance, uint8_t report_id,
                               hid_report_type_t report_type, uint8_t* buffer,
                               uint16_t reqlen)
{
    (void)instance;
    (void)report_id;
    (void)report_type;
    (void)buffer;
    (void)reqlen;
    return 0;
}

void tud_hid_set_report_cb(uint8_t instance, uint8_t report_id,
                           hid_report_type_t report_type,
                           uint8_t const* buffer, uint16_t bufsize)
{
    (void)instance;
    (void)report_id;
    (void)report_type;
    (void)buffer;
    (void)bufsize;
}
#endif

static uint16_t _desc_str[64];

// Invoked when received GET STRING DESCRIPTOR request
// Application return pointer to descriptor, whose contents must exist long enough for transfer to complete
uint16_t const *tud_descriptor_string_cb(uint8_t index, uint16_t langid)
{
    (void)langid;

    uint8_t chr_count;

    if (index == 0) {
        memcpy(&_desc_str[1], string_desc_arr[0], 2);
        chr_count = 1;
    } else {

        if (!(index < sizeof(string_desc_arr) / sizeof(string_desc_arr[0]))) {
            return NULL;
        }

        const char *str = string_desc_arr[index];
#if ENABLE_USB_DISPLAY
        if (index == STR_INDEX_VENDOR && !muse_usb_display_profile_enabled()) {
            str = USB_DISPLAY_DISABLED_STR;
        }
#endif

        // Cap at max char
        chr_count = (uint8_t) strlen(str);
        if (chr_count > 63) {
            chr_count = 63;
        }

        for (uint8_t i = 0; i < chr_count; i++) {
            _desc_str[1 + i] = str[i];
        }
    }

    // first byte is length (including header), second byte is string type
    _desc_str[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2 * chr_count + 2));

    return _desc_str;
}
