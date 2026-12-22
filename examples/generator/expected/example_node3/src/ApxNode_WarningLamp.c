/*****************************************************************************
 * \file      ApxNode_WarningLamp.c
 * \brief     Generated static APX node implementation (WarningLamp)
******************************************************************************/

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "ApxNode_WarningLamp.h"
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

#define APX_TX_OFFSET_WARNINGACTIVE 0u
#define APX_TX_LEN_WARNINGACTIVE 1u

//////////////////////////////////////////////////////////////////////////////
// PRIVATE VARIABLES
//////////////////////////////////////////////////////////////////////////////
static char const m_definition_text[] =
  "APX/1.3\n"
  "N\"WarningLamp\"\n"
  "P\"WarningActive\"b:=0\n";

static apx_static_node_desc_t const m_node_desc = {
  "WarningLamp",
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
  NULL,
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
apx_error_t ApxNode_Attach_WarningLamp(struct apx_client_tag *client)
{
  if (client == NULL)
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  return apx_client_attach_static_node(client, &m_node_desc, NULL, &m_node);
}

void ApxNode_Detach_WarningLamp(void)
{
  m_node = NULL;
}

struct apx_node_instance_tag *ApxNode_GetNodeInstance_WarningLamp(void)
{
  return m_node;
}

bool ApxNode_IsConnected_WarningLamp(void)
{
  return apx_static_node_is_connected(m_node);
}

bool ApxNode_IsConnected_WarningLamp_WarningActive(void)
{
  return ApxNode_GetConnectionCount_WarningLamp_WarningActive() > 0u;
}

apx_port_count_t ApxNode_GetConnectionCount_WarningLamp_WarningActive(void)
{
  return apx_static_node_get_provide_port_connection_count(m_node, APX_WARNINGLAMP_PROVIDE_PORT_WARNINGACTIVE);
}

apx_error_t ApxNode_Write_WarningLamp_WarningActive(bool val)
{
  if (m_node == NULL)
  {
    return APX_NULL_PTR_ERROR;
  }
  uint8_t buf[APX_TX_LEN_WARNINGACTIVE];
  buf[0] = val ? 1u : 0u;
  return apx_static_node_write_provide_data(m_node, APX_TX_OFFSET_WARNINGACTIVE, &buf[0], sizeof(buf));
}
