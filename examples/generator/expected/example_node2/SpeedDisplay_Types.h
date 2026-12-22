/*****************************************************************************
 * \file      SpeedDisplay_Types.h
 * \brief     Signal type definitions for static node SpeedDisplay
******************************************************************************/
#ifndef SPEEDDISPLAY_TYPES_H
#define SPEEDDISPLAY_TYPES_H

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
#define EngineRpm_LOWER_LIMIT ((uint16_t)0u)
#define EngineRpm_UPPER_LIMIT ((uint16_t)20000u)

#ifdef __cplusplus
}
#endif // extern "C"

#endif // SPEEDDISPLAY_TYPES_H
