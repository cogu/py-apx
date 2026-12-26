#ifndef BSTR_STUB_H
#define BSTR_STUB_H

#include <stddef.h>

static inline size_t bstr_strlen(char const *str, size_t max_len)
{
  if (str == NULL)
  {
    return 0u;
  }
  size_t len = 0u;
  while ((len < max_len) && (str[len] != '\0'))
  {
    ++len;
  }
  return len;
}

#endif /* BSTR_STUB_H */
