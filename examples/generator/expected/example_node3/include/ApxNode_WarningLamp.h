/*****************************************************************************
 * \file      ApxNode_WarningLamp.h
 * \brief     Generated static APX node API for WarningLamp
******************************************************************************/
#ifndef APXNODE_WARNINGLAMP_H
#define APXNODE_WARNINGLAMP_H

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "apx/error.h"
#include "apx/types.h"
#include <stdbool.h>

#ifdef __cplusplus
extern "C"
{
#endif

//////////////////////////////////////////////////////////////////////////////
// PUBLIC CONSTANTS AND DATA TYPES
//////////////////////////////////////////////////////////////////////////////
struct apx_client_tag;
struct apx_node_instance_tag;

#define APX_WARNINGLAMP_PROVIDE_PORT_WARNINGACTIVE ((apx_port_id_t)0u)

//////////////////////////////////////////////////////////////////////////////
// PUBLIC FUNCTION PROTOTYPES
//////////////////////////////////////////////////////////////////////////////
apx_error_t ApxNode_Attach_WarningLamp(struct apx_client_tag *client);
void ApxNode_Detach_WarningLamp(void);
struct apx_node_instance_tag *ApxNode_GetNodeInstance_WarningLamp(void);
bool ApxNode_IsConnected_WarningLamp(void);

bool ApxNode_IsConnected_WarningLamp_WarningActive(void);
apx_port_count_t ApxNode_GetConnectionCount_WarningLamp_WarningActive(void);

apx_error_t ApxNode_Write_WarningLamp_WarningActive(bool val);

#ifdef __cplusplus
}
#endif // extern "C"

#endif // APXNODE_WARNINGLAMP_H
