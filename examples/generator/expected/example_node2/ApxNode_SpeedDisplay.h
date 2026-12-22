/*****************************************************************************
 * \file      ApxNode_SpeedDisplay.h
 * \brief     Generated static APX node API for SpeedDisplay
******************************************************************************/
#ifndef APXNODE_SPEEDDISPLAY_H
#define APXNODE_SPEEDDISPLAY_H

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "SpeedDisplay_Types.h"
#include "apx/error.h"
#include "apx/types.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

//////////////////////////////////////////////////////////////////////////////
// PUBLIC CONSTANTS AND DATA TYPES
//////////////////////////////////////////////////////////////////////////////
struct apx_client_tag;
struct apx_node_instance_tag;

#define APX_SPEEDDISPLAY_REQUIRE_PORT_ENGINERPM ((apx_port_id_t)0u)

//////////////////////////////////////////////////////////////////////////////
// PUBLIC FUNCTION PROTOTYPES
//////////////////////////////////////////////////////////////////////////////
apx_error_t ApxNode_Attach_SpeedDisplay(struct apx_client_tag *client);
void ApxNode_Detach_SpeedDisplay(void);
struct apx_node_instance_tag *ApxNode_GetNodeInstance_SpeedDisplay(void);
bool ApxNode_IsConnected_SpeedDisplay(void);

bool ApxNode_IsConnected_SpeedDisplay_EngineRpm(void);
apx_port_count_t ApxNode_GetConnectionCount_SpeedDisplay_EngineRpm(void);

apx_error_t ApxNode_Read_SpeedDisplay_EngineRpm(uint16_t *val);

#ifdef __cplusplus
}
#endif // extern "C"

#endif // APXNODE_SPEEDDISPLAY_H
