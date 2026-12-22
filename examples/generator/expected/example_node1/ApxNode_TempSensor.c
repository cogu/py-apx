/*****************************************************************************
 * \file      ApxNode_TempSensor.c
 * \brief     Generated static APX node implementation (TempSensor)
******************************************************************************/

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "ApxNode_TempSensor.h"
#include "apx/static_node.h"
#include "pack.h"
#include <stddef.h>

//////////////////////////////////////////////////////////////////////////////
// PRIVATE CONSTANTS AND DATA TYPES
//////////////////////////////////////////////////////////////////////////////
#define APX_OUT_PORT_DATA_LEN 1u
#define APX_IN_PORT_DATA_LEN 0u

#define APX_NUM_PROVIDE_PORTS 1u
#define APX_NUM_REQUIRE_PORTS 0u

#define APX_TX_OFFSET_AMBIENTTEMP 0u
#define APX_TX_LEN_AMBIENTTEMP 1u

//////////////////////////////////////////////////////////////////////////////
// PRIVATE VARIABLES
//////////////////////////////////////////////////////////////////////////////
static char const m_definition_text[] =
  "APX/1.3\n"
  "N\"TempSensor\"\n"
  "T\"AmbientTemp_t\"c(-40,125)\n"
  "P\"AmbientTemp\"T[\"AmbientTemp_t\"]:=20\n";

static uint8_t const m_provide_init_data[APX_OUT_PORT_DATA_LEN] = {
  0x14u, // AmbientTemp := 20
};

static apx_static_node_desc_t const m_node_desc = {
  "TempSensor",
  1,
  3,
  (uint8_t const *)&m_definition_text[0],
  (apx_size_t)(sizeof(m_definition_text) - 1u),
  NULL,
  0u,
  0u,
  false,
  {0u},
  RMF_SIGNATURE_TYPE_NONE,
  {0u},
  APX_NUM_PROVIDE_PORTS,
  &m_provide_init_data[0],
  APX_OUT_PORT_DATA_LEN,
  APX_NUM_REQUIRE_PORTS,
  NULL,
  APX_IN_PORT_DATA_LEN,
  NULL,
  NULL,
};

static struct apx_node_instance_tag *m_node = NULL;

//////////////////////////////////////////////////////////////////////////////
// PUBLIC FUNCTIONS
//////////////////////////////////////////////////////////////////////////////
apx_error_t ApxNode_Attach_TempSensor(struct apx_client_tag *client)
{
  if (client == NULL)
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  return apx_client_attach_static_node(client, &m_node_desc, NULL, &m_node);
}

void ApxNode_Detach_TempSensor(void)
{
  m_node = NULL;
}

struct apx_node_instance_tag *ApxNode_GetNodeInstance_TempSensor(void)
{
  return m_node;
}

bool ApxNode_IsConnected_TempSensor(void)
{
  return apx_static_node_is_connected(m_node);
}

bool ApxNode_IsConnected_TempSensor_AmbientTemp(void)
{
  return ApxNode_GetConnectionCount_TempSensor_AmbientTemp() > 0u;
}

apx_port_count_t ApxNode_GetConnectionCount_TempSensor_AmbientTemp(void)
{
  return apx_static_node_get_provide_port_connection_count(m_node, APX_TEMPSENSOR_PROVIDE_PORT_AMBIENTTEMP);
}

apx_error_t ApxNode_Write_TempSensor_AmbientTemp(AmbientTemp_t val)
{
  if (m_node == NULL)
  {
    return APX_NULL_PTR_ERROR;
  }
  if ((val < AmbientTemp_t_LOWER_LIMIT) || (val > AmbientTemp_t_UPPER_LIMIT))
  {
    return APX_VALUE_RANGE_ERROR;
  }
  uint8_t buf[APX_TX_LEN_AMBIENTTEMP];
  cutil_pack_i8(&buf[0], val);
  return apx_static_node_write_provide_data(m_node, APX_TX_OFFSET_AMBIENTTEMP, &buf[0], sizeof(buf));
}
