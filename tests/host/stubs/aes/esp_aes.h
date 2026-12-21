#pragma once
#include <mbedtls/aes.h>
typedef mbedtls_aes_context esp_aes_context;
#define ESP_AES_DECRYPT MBEDTLS_AES_DECRYPT
#define esp_aes_init mbedtls_aes_init
#define esp_aes_free mbedtls_aes_free
#define esp_aes_setkey mbedtls_aes_setkey_dec
#define esp_aes_crypt_cbc mbedtls_aes_crypt_cbc
