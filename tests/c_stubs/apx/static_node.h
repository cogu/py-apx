#ifndef APX_STATIC_NODE_H
#define APX_STATIC_NODE_H

#include "apx/error.h"
#include "apx/types.h"
#include <stdbool.h>
#include <stdint.h>

#define RMF_SHA256_SIZE 32u
#define RMF_SIGNATURE_SIZE_ECDSA_P256 64u

typedef enum rmf_signature_type_tag
{
  RMF_SIGNATURE_TYPE_NONE = 0,
  RMF_SIGNATURE_TYPE_ECDSA_P256 = 1
} rmf_signature_type_t;

struct apx_client_tag;
struct apx_node_instance_tag;

typedef void(apx_static_require_data_written_func_t)(void *arg, uint32_t offset, uint8_t const *data, apx_size_t size);
typedef void(apx_static_require_port_dispatch_func_t)(void *arg, uint8_t const *data, apx_size_t size);
typedef void(apx_static_port_count_written_func_t)(void *arg, apx_port_id_t first_port_id, apx_size_t num_ports);

typedef struct apx_static_node_handlers_tag
{
  void *arg;
  apx_static_require_port_dispatch_func_t *const *require_port_dispatch;
  apx_static_require_data_written_func_t *on_require_data_written;
  apx_static_port_count_written_func_t *on_provide_port_count_written;
  apx_static_port_count_written_func_t *on_require_port_count_written;
} apx_static_node_handlers_t;

typedef struct apx_static_node_desc_tag
{
  char const *name;
  int32_t major_version;
  int32_t minor_version;
  uint8_t const *definition_data;
  apx_size_t definition_size;
  uint8_t const *compressed_definition_data;
  apx_size_t compressed_definition_size;
  apx_size_t uncompressed_definition_size;
  bool has_definition_sha256;
  uint8_t definition_sha256[RMF_SHA256_SIZE];
  rmf_signature_type_t signature_type;
  uint8_t signature_data[RMF_SIGNATURE_SIZE_ECDSA_P256];
  apx_size_t num_provide_ports;
  uint8_t const *provide_init_data;
  apx_size_t provide_data_size;
  apx_size_t num_require_ports;
  uint8_t const *require_init_data;
  apx_size_t require_data_size;
  uint16_t const *require_port_offsets_u16;
  uint32_t const *require_port_offsets_u32;
} apx_static_node_desc_t;

apx_error_t apx_client_attach_static_node(
  struct apx_client_tag *self,
  apx_static_node_desc_t const *desc,
  apx_static_node_handlers_t const *handlers,
  struct apx_node_instance_tag **out_node);

apx_error_t apx_static_node_read_require_data(
  struct apx_node_instance_tag const *self, apx_size_t offset, uint8_t *dest, apx_size_t size);

apx_error_t apx_static_node_write_provide_data(
  struct apx_node_instance_tag *self, apx_size_t offset, uint8_t const *src, apx_size_t size);

bool apx_static_node_is_connected(struct apx_node_instance_tag const *self);

apx_port_count_t apx_static_node_get_provide_port_connection_count(
  struct apx_node_instance_tag const *self, apx_port_id_t port_id);

apx_port_count_t apx_static_node_get_require_port_connection_count(
  struct apx_node_instance_tag const *self, apx_port_id_t port_id);

#endif /* APX_STATIC_NODE_H */
