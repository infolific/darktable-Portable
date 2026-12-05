# Cross-compiles the launcher with MinGW-w64 (Linux: apt install gcc-mingw-w64-x86-64).
MINGW   ?= x86_64-w64-mingw32-
CC      = $(MINGW)gcc
WINDRES = $(MINGW)windres
CFLAGS  ?= -O2 -Wall -Wextra -municode -mwindows -static
LDLIBS  = -lshlwapi -lshell32

darktablePortable.exe: darktablePortable.c darktablePortable_res.o
	$(CC) $(CFLAGS) -o $@ darktablePortable.c darktablePortable_res.o $(LDLIBS)

darktablePortable_res.o: darktablePortable.rc darktablePortable.manifest darktable.ico
	$(WINDRES) darktablePortable.rc -O coff -o $@

clean:
	rm -f darktablePortable.exe darktablePortable_res.o

.PHONY: clean
