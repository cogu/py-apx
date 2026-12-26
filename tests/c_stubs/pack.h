#ifndef CUTIL_PACK_STUB_H
#define CUTIL_PACK_STUB_H

#include <stdint.h>
#include <string.h>

static inline void cutil_pack_u8(uint8_t *p, uint8_t v)
{
  p[0] = v;
}

static inline uint8_t cutil_unpack_u8(uint8_t const *p)
{
  return p[0];
}

static inline void cutil_pack_i8(uint8_t *p, int8_t v)
{
  uint8_t u = (uint8_t)v;
  p[0] = u;
}

static inline int8_t cutil_unpack_i8(uint8_t const *p)
{
  int8_t v = 0;
  memcpy(&v, p, sizeof(v));
  return v;
}

static inline void cutil_pack_u16_le(uint8_t *p, uint16_t v)
{
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static inline uint16_t cutil_unpack_u16_le(uint8_t const *p)
{
  return (uint16_t)((uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8));
}

static inline void cutil_pack_i16_le(uint8_t *p, int16_t v)
{
  cutil_pack_u16_le(p, (uint16_t)v);
}

static inline int16_t cutil_unpack_i16_le(uint8_t const *p)
{
  uint16_t u = cutil_unpack_u16_le(p);
  int16_t v = 0;
  memcpy(&v, &u, sizeof(v));
  return v;
}

static inline void cutil_pack_u32_le(uint8_t *p, uint32_t v)
{
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)((v >> 8) & 0xFFu);
  p[2] = (uint8_t)((v >> 16) & 0xFFu);
  p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline uint32_t cutil_unpack_u32_le(uint8_t const *p)
{
  return ((uint32_t)p[0]) | (((uint32_t)p[1]) << 8) | (((uint32_t)p[2]) << 16) | (((uint32_t)p[3]) << 24);
}

static inline void cutil_pack_i32_le(uint8_t *p, int32_t v)
{
  cutil_pack_u32_le(p, (uint32_t)v);
}

static inline int32_t cutil_unpack_i32_le(uint8_t const *p)
{
  uint32_t u = cutil_unpack_u32_le(p);
  int32_t v = 0;
  memcpy(&v, &u, sizeof(v));
  return v;
}

static inline void cutil_pack_u64_le(uint8_t *p, uint64_t v)
{
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)((v >> 8) & 0xFFu);
  p[2] = (uint8_t)((v >> 16) & 0xFFu);
  p[3] = (uint8_t)((v >> 24) & 0xFFu);
  p[4] = (uint8_t)((v >> 32) & 0xFFu);
  p[5] = (uint8_t)((v >> 40) & 0xFFu);
  p[6] = (uint8_t)((v >> 48) & 0xFFu);
  p[7] = (uint8_t)((v >> 56) & 0xFFu);
}

static inline uint64_t cutil_unpack_u64_le(uint8_t const *p)
{
  return ((uint64_t)p[0])
    | (((uint64_t)p[1]) << 8)
    | (((uint64_t)p[2]) << 16)
    | (((uint64_t)p[3]) << 24)
    | (((uint64_t)p[4]) << 32)
    | (((uint64_t)p[5]) << 40)
    | (((uint64_t)p[6]) << 48)
    | (((uint64_t)p[7]) << 56);
}

static inline void cutil_pack_i64_le(uint8_t *p, int64_t v)
{
  cutil_pack_u64_le(p, (uint64_t)v);
}

static inline int64_t cutil_unpack_i64_le(uint8_t const *p)
{
  uint64_t u = cutil_unpack_u64_le(p);
  int64_t v = 0;
  memcpy(&v, &u, sizeof(v));
  return v;
}

#endif /* CUTIL_PACK_STUB_H */
