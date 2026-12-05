# Cross-compiles the launcher with MinGW-w64 (Linux: apt install gcc-mingw-w64-x86-64).
MINGW   ?= x86_64-w64-mingw32-
CC      = $(MINGW)gcc
WINDRES = $(MINGW)windres
CFLAGS  ?= -O2 -Wall -Wextra -municode -mwindows -static
LDLIBS  = -lshlwapi -lshell32

DarktablePortable.exe: DarktablePortable.c DarktablePortable_res.o
	$(CC) $(CFLAGS) -o $@ DarktablePortable.c DarktablePortable_res.o $(LDLIBS)

DarktablePortable_res.o: DarktablePortable.rc DarktablePortable.manifest darktable.ico
	$(WINDRES) DarktablePortable.rc -O coff -o $@

clean:
	rm -f DarktablePortable.exe DarktablePortable_res.o

.PHONY: clean
