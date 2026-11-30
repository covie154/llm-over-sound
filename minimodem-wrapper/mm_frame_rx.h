#ifndef MM_FRAME_RX_H
#define MM_FRAME_RX_H

#define MM_V11_MAX_FRAME 511

typedef struct {
    char data[MM_V11_MAX_FRAME];
    int len;
} mm_frame_rx;

/* Return the complete candidate length, keeping its bytes until the next feed. */
static int mm_frame_feed(mm_frame_rx *rx, char byte)
{
    if (byte == 0x1e)
        rx->len = 0;
    else if (!rx->len)
        return 0;
    if (rx->len == MM_V11_MAX_FRAME - 1 && byte != '\n') {
        rx->len = 0;
        return 0;
    }
    rx->data[rx->len++] = byte;
    if (byte != '\n')
        return 0;
    int size = rx->len;
    rx->len = 0;
    return size;
}

#endif
