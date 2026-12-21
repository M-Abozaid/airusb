#pragma once
#include <cstdlib>
static inline void esp_fill_random(void *b, size_t n) { for (size_t i = 0; i < n; i++) ((unsigned char *) b)[i] = rand(); }
