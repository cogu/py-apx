#ifndef ADT_UTF8_STUB_H
#define ADT_UTF8_STUB_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* RFC-3629 UTF-8 validator stub for self-contained C99 unit tests. */
static inline bool adt_utf8_is_valid(uint8_t const *data, size_t len)
{
  if ((data == NULL) && (len > 0u))
  {
    return false;
  }
  size_t i = 0u;
  while (i < len)
  {
    uint8_t const b0 = data[i];
    if (b0 <= 0x7Fu)
    {
      i += 1u;
    }
    else if ((b0 >= 0xC2u) && (b0 <= 0xDFu))
    {
      if ((i + 1u) >= len)
      {
        return false;
      }
      uint8_t const b1 = data[i + 1u];
      if ((b1 & 0xC0u) != 0x80u)
      {
        return false;
      }
      i += 2u;
    }
    else if ((b0 >= 0xE0u) && (b0 <= 0xEFu))
    {
      if ((i + 2u) >= len)
      {
        return false;
      }
      uint8_t const b1 = data[i + 1u];
      uint8_t const b2 = data[i + 2u];
      if (((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u))
      {
        return false;
      }
      if ((b0 == 0xE0u) && (b1 < 0xA0u))
      {
        return false; /* overlong */
      }
      if ((b0 == 0xEDu) && (b1 >= 0xA0u))
      {
        return false; /* UTF-16 surrogate */
      }
      i += 3u;
    }
    else if ((b0 >= 0xF0u) && (b0 <= 0xF4u))
    {
      if ((i + 3u) >= len)
      {
        return false;
      }
      uint8_t const b1 = data[i + 1u];
      uint8_t const b2 = data[i + 2u];
      uint8_t const b3 = data[i + 3u];
      if (((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u) || ((b3 & 0xC0u) != 0x80u))
      {
        return false;
      }
      if ((b0 == 0xF0u) && (b1 < 0x90u))
      {
        return false; /* overlong */
      }
      if ((b0 == 0xF4u) && (b1 >= 0x90u))
      {
        return false; /* > U+10FFFF */
      }
      i += 4u;
    }
    else
    {
      return false;
    }
  }
  return true;
}

#endif /* ADT_UTF8_STUB_H */
