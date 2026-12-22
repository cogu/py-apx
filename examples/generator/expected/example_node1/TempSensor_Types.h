/*****************************************************************************
 * \file      TempSensor_Types.h
 * \brief     Signal type definitions for static node TempSensor
******************************************************************************/
#ifndef TEMPSENSOR_TYPES_H
#define TEMPSENSOR_TYPES_H

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

//////////////////////////////////////////////////////////////////////////////
// PUBLIC CONSTANTS AND DATA TYPES
//////////////////////////////////////////////////////////////////////////////
typedef int8_t AmbientTemp_t;
#define AmbientTemp_t_LOWER_LIMIT ((AmbientTemp_t)-40)
#define AmbientTemp_t_UPPER_LIMIT ((AmbientTemp_t)125)

#ifdef __cplusplus
}
#endif // extern "C"

#endif // TEMPSENSOR_TYPES_H
