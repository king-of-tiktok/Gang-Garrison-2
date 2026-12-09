#pragma once
#ifndef _WIN32
#define __declspec(x) __attribute__((visibility("default")))
#endif
