#ifndef APX_ERROR_H
#define APX_ERROR_H

typedef enum apx_error_tag
{
  APX_NO_ERROR = 0,
  APX_INVALID_ARGUMENT_ERROR = 1,
  APX_NULL_PTR_ERROR = 2,
  APX_VALUE_RANGE_ERROR = 3,
  APX_VALUE_LENGTH_ERROR = 4,
  APX_VALUE_CONVERSION_ERROR = 5
} apx_error_t;

#endif /* APX_ERROR_H */
