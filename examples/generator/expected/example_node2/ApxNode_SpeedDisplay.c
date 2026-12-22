/*****************************************************************************
 * \file      ApxNode_SpeedDisplay.c
 * \brief     Generated static APX node implementation (SpeedDisplay)
******************************************************************************/

//////////////////////////////////////////////////////////////////////////////
// INCLUDES
//////////////////////////////////////////////////////////////////////////////
#include "ApxNode_SpeedDisplay.h"
#include "apx/static_node.h"
#include "pack.h"
#include <stddef.h>

//////////////////////////////////////////////////////////////////////////////
// PRIVATE CONSTANTS AND DATA TYPES
//////////////////////////////////////////////////////////////////////////////
#define APX_OUT_PORT_DATA_LEN 0u
#define APX_IN_PORT_DATA_LEN 2u

#define APX_NUM_PROVIDE_PORTS 0u
#define APX_NUM_REQUIRE_PORTS 1u

#define APX_RX_OFFSET_ENGINERPM 0u
#define APX_RX_LEN_ENGINERPM 2u

//////////////////////////////////////////////////////////////////////////////
// PRIVATE FUNCTION PROTOTYPES
//////////////////////////////////////////////////////////////////////////////
static apx_error_t unpack_EngineRpm(uint8_t const *buf, apx_size_t size, uint16_t *val);

//////////////////////////////////////////////////////////////////////////////
// PRIVATE VARIABLES
//////////////////////////////////////////////////////////////////////////////
static char const m_definition_text[] =
  "APX/1.3\n"
  "N\"SpeedDisplay\"\n"
  "R\"EngineRpm\"S(0,20000):=800\n";

static uint8_t const m_require_init_data[APX_IN_PORT_DATA_LEN] = {
  0x20u, 0x03u, // EngineRpm := 800
};

static uint16_t const m_require_port_offsets[APX_NUM_REQUIRE_PORTS + 1u] = {
  APX_RX_OFFSET_ENGINERPM,
  APX_IN_PORT_DATA_LEN,
};

static apx_static_node_desc_t const m_node_desc = {
  "SpeedDisplay",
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
  &m_require_init_data[0],
  APX_IN_PORT_DATA_LEN,
  &m_require_port_offsets[0],
  NULL,
};

static struct apx_node_instance_tag *m_node = NULL;

//////////////////////////////////////////////////////////////////////////////
// PUBLIC FUNCTIONS
//////////////////////////////////////////////////////////////////////////////
apx_error_t ApxNode_Attach_SpeedDisplay(struct apx_client_tag *client)
{
  if (client == NULL)
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  return apx_client_attach_static_node(client, &m_node_desc, NULL, &m_node);
}

void ApxNode_Detach_SpeedDisplay(void)
{
  m_node = NULL;
}

struct apx_node_instance_tag *ApxNode_GetNodeInstance_SpeedDisplay(void)
{
  return m_node;
}

bool ApxNode_IsConnected_SpeedDisplay(void)
{
  return apx_static_node_is_connected(m_node);
}

bool ApxNode_IsConnected_SpeedDisplay_EngineRpm(void)
{
  return ApxNode_GetConnectionCount_SpeedDisplay_EngineRpm() > 0u;
}

apx_port_count_t ApxNode_GetConnectionCount_SpeedDisplay_EngineRpm(void)
{
  return apx_static_node_get_require_port_connection_count(m_node, APX_SPEEDDISPLAY_REQUIRE_PORT_ENGINERPM);
}

apx_error_t ApxNode_Read_SpeedDisplay_EngineRpm(uint16_t *val)
{
  if (val == NULL)
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  if (m_node == NULL)
  {
    return APX_NULL_PTR_ERROR;
  }
  uint8_t buf[APX_RX_LEN_ENGINERPM];
  apx_error_t const rc = apx_static_node_read_require_data(m_node, APX_RX_OFFSET_ENGINERPM, &buf[0], sizeof(buf));
  if (rc != APX_NO_ERROR)
  {
    return rc;
  }
  return unpack_EngineRpm(&buf[0], sizeof(buf), val);
}

//////////////////////////////////////////////////////////////////////////////
// PRIVATE FUNCTIONS
//////////////////////////////////////////////////////////////////////////////
static apx_error_t unpack_EngineRpm(uint8_t const *buf, apx_size_t size, uint16_t *val)
{
  if ((buf == NULL) || (val == NULL) || (size < APX_RX_LEN_ENGINERPM))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  uint16_t const parsed = cutil_unpack_u16_le(&buf[0]);
  if (parsed > EngineRpm_UPPER_LIMIT)
  {
    return APX_VALUE_RANGE_ERROR;
  }
  *val = parsed;
  return APX_NO_ERROR;
}
