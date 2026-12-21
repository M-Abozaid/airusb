#pragma once
#include <cstdint>
#include <ctime>
static inline uint32_t millis() { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000u + t.tv_nsec / 1000000u; }
