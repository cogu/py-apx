/*****************************************************************************
 * \file      ApxNode_TempSensor.h
 * \brief     Generated static APX node API for TempSensor
******************************************************************************/
#ifndef APXNODE_TEMPSENSOR_H
#define APXNODE_TEMPSENSOR_H

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "TempSensor_Types.h"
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

#define APX_TEMPSENSOR_PROVIDE_PORT_AMBIENTTEMP ((apx_port_id_t)0u)

//////////////////////////////////////////////////////////////////////////////
// PUBLIC FUNCTION PROTOTYPES
//////////////////////////////////////////////////////////////////////////////
apx_error_t ApxNode_Attach_TempSensor(struct apx_client_tag *client);
void ApxNode_Detach_TempSensor(void);
struct apx_node_instance_tag *ApxNode_GetNodeInstance_TempSensor(void);
bool ApxNode_IsConnected_TempSensor(void);

bool ApxNode_IsConnected_TempSensor_AmbientTemp(void);
apx_port_count_t ApxNode_GetConnectionCount_TempSensor_AmbientTemp(void);

apx_error_t ApxNode_Write_TempSensor_AmbientTemp(AmbientTemp_t val);

#ifdef __cplusplus
}
#endif // extern "C"

#endif // APXNODE_TEMPSENSOR_H
