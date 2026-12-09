GG2NATIVE := $(CURDIR)/Universal_System/Extensions/GG2Native

SOURCES += Universal_System/Extensions/GG2Native/wrappers.cpp
SOURCES += $(patsubst $(CURDIR)/%,%,$(shell find $(GG2NATIVE)/faucet -name '*.cpp'))
SOURCES += Universal_System/Extensions/GG2Native/gg2dll/GG2DLL.cpp
SOURCES += Universal_System/Extensions/GG2Native/gg2dll/md5.c

# Faucet marks exports with __declspec; compat.h maps it for GCC/Clang.
override CXXFLAGS += -I$(GG2NATIVE) -I$(GG2NATIVE)/faucet/tcp -I$(GG2NATIVE)/include -include $(GG2NATIVE)/compat.h
# ndk-build disables exceptions and RTTI by default; Faucet and Asio use both.
override CXXFLAGS += -fexceptions -frtti
