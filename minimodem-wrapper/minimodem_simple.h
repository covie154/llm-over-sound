/**
 * minimodem_simple.h - Simple wrapper for the minimodem FSK modem
 *
 * Mirrors the ggwave_simple.h API surface exactly so the AHK frontend keeps
 * its DllCall model and the Python ctypes binding stays symmetric. The only
 * API change vs. ggwave_simple is that the old `protocolId` parameter becomes
 * `baud` (and `set_protocol` becomes `set_baud`).
 *
 * NOTE: In Plan 07-01 these are declarations only; the bodies (public API +
 * background RX thread + queue) are implemented in Plan 07-02.
 */

#ifndef MINIMODEM_SIMPLE_H
#define MINIMODEM_SIMPLE_H

#ifdef _WIN32
    #ifdef MINIMODEM_SIMPLE_BUILD
        #define MINIMODEM_SIMPLE_API __declspec(dllexport)
    #else
        #define MINIMODEM_SIMPLE_API __declspec(dllimport)
    #endif
#else
    /* Linux/.so build: default visibility export */
    #ifdef MINIMODEM_SIMPLE_BUILD
        #define MINIMODEM_SIMPLE_API __attribute__((visibility("default")))
    #else
        #define MINIMODEM_SIMPLE_API
    #endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Initialize the minimodem system with specified audio devices.
 *
 * @param playbackDeviceId  Index of the playback device (speaker), -1 for default
 * @param captureDeviceId   Index of the capture device (microphone), -1 for default
 * @param baud              FSK baud rate (link parameter; both ends MUST match).
 *                          Default recommended: 1200.
 * @return 0 on success, negative on error
 */
MINIMODEM_SIMPLE_API int minimodem_simple_init(int playbackDeviceId, int captureDeviceId, int baud);

/**
 * Get the number of available playback devices.
 * @return Number of playback devices
 */
MINIMODEM_SIMPLE_API int minimodem_simple_get_playback_device_count(void);

/**
 * Get the number of available capture devices.
 * @return Number of capture devices
 */
MINIMODEM_SIMPLE_API int minimodem_simple_get_capture_device_count(void);

/**
 * Get the name of a playback device.
 * @param deviceId  Device index
 * @return Device name string (valid until next call or cleanup)
 */
MINIMODEM_SIMPLE_API const char* minimodem_simple_get_playback_device_name(int deviceId);

/**
 * Get the name of a capture device.
 * @param deviceId  Device index
 * @return Device name string (valid until next call or cleanup)
 */
MINIMODEM_SIMPLE_API const char* minimodem_simple_get_capture_device_name(int deviceId);

/**
 * Send a text message via audio (FSK modulation to the playback device).
 *
 * @param message   Null-terminated string to send
 * @param volume    Volume level (1-100); maps to TX tone amplitude
 * @return 0 on success, negative on error
 */
MINIMODEM_SIMPLE_API int minimodem_simple_send(const char* message, int volume);

/**
 * Check if currently transmitting.
 * @return 1 if transmitting, 0 if not
 */
MINIMODEM_SIMPLE_API int minimodem_simple_is_transmitting(void);

/**
 * Process housekeeping (called regularly by the frontend loop).
 * With the background RX thread doing the demod pumping, this is a near no-op
 * kept for API compatibility with the ggwave wrapper.
 * @return 0 on success, negative on error
 */
MINIMODEM_SIMPLE_API int minimodem_simple_process(void);

/**
 * Drain one received newline-delimited message into buffer.
 * @return Length of received message, 0 if none, negative on error
 */
MINIMODEM_SIMPLE_API int minimodem_simple_receive(char* buffer, int bufferSize);

/* v1.1 uses 1200 baud. Receive returns raw RS-through-LF bytes and their age.
 * Send returns after playout or cancellation. -4 means playout could not be stopped. */
MINIMODEM_SIMPLE_API int minimodem_simple_init_v11(int playbackDeviceId, int captureDeviceId);
MINIMODEM_SIMPLE_API int minimodem_simple_receive_v11(char *buffer, int capacity, unsigned int *age_ms);
MINIMODEM_SIMPLE_API int minimodem_simple_send_v11(const char *burst, int volume, unsigned int timeout_ms);

/* v1.2 uses independent bands. backend is 0 for Windows or 1 for the Pi.
 * start copies one frame. poll returns 1 while busy, 0 on success, or an error
 * after playout stops. Consume the result before starting another frame. */
MINIMODEM_SIMPLE_API int minimodem_simple_init_v12(int playbackDeviceId, int captureDeviceId, int backend);
/* Both peers select the same fixed rate (1200 or 2400) when opening the link. */
MINIMODEM_SIMPLE_API int minimodem_simple_init_v12_baud(int playbackDeviceId, int captureDeviceId, int backend, int baud);
MINIMODEM_SIMPLE_API int minimodem_simple_start_v12(const char *frame, int volume, unsigned int timeout_ms);
MINIMODEM_SIMPLE_API int minimodem_simple_poll_v12(void);
MINIMODEM_SIMPLE_API int minimodem_simple_receive_v12(char *buffer, int capacity, unsigned int *age_ms);

/**
 * Set the FSK baud rate (rebuilds the fsk plan). Replaces set_protocol.
 * @param baud  Baud rate (both ends MUST match)
 * @return 0 on success, negative on error
 */
MINIMODEM_SIMPLE_API int minimodem_simple_set_baud(int baud);

/**
 * Clean up and release all resources (joins the RX thread, closes streams).
 */
MINIMODEM_SIMPLE_API void minimodem_simple_cleanup(void);

/**
 * Get the last error message.
 * @return Error message string
 */
MINIMODEM_SIMPLE_API const char* minimodem_simple_get_error(void);

#ifdef __cplusplus
}
#endif

#endif // MINIMODEM_SIMPLE_H
