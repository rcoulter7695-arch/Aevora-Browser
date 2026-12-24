set -e
out=../v130/Aevora-1.0.0-rc15-x86_64.AppImage
cp runtime "$out"
LD_LIBRARY_PATH=$PWD/sq/usr/lib/x86_64-linux-gnu sq/usr/bin/mksquashfs AppDir "$out" -offset $(stat -c%s runtime) -noappend -all-root -comp zstd -Xcompression-level 5 -processors 4 -no-progress >image.log
dd if=runtime of="$out" conv=notrunc status=none
chmod +x "$out"
HOME=$PWD/temp-home QT_QPA_PLATFORM=offscreen "$out" --appimage-extract-and-run --self-test
