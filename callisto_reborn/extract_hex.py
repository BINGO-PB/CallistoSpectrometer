#!/usr/bin/env python3
"""
Extract firmware binary and readable strings from an Intel HEX file.
"""
import sys
import os

def parse_hex(filepath):
    """Parse Intel HEX file and return binary data as bytes."""
    data = bytearray()
    base_addr = 0
    
    with open(filepath, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line[0] != ':':
                continue
            try:
                byte_count = int(line[1:3], 16)
                address = int(line[3:7], 16)
                record_type = int(line[7:9], 16)
                
                if record_type == 0x00:  # Data record
                    payload = bytes.fromhex(line[9:9 + byte_count * 2])
                    # Handle extended address if needed (we use I8HEX for AVR)
                    abs_addr = base_addr + address
                    # Extend the bytearray if needed
                    needed = abs_addr + byte_count - len(data)
                    if needed > 0:
                        data.extend(b'\xFF' * needed)
                    data[abs_addr:abs_addr + byte_count] = payload
                    
                elif record_type == 0x01:  # EOF
                    break
                elif record_type == 0x02:  # Extended segment address
                    base_addr = int(line[9:13], 16) * 16
                elif record_type == 0x04:  # Extended linear address
                    base_addr = int(line[9:13], 16) * 65536
            except Exception as e:
                print(f"Error parsing line: {line[:20]}... - {e}", file=sys.stderr)
                continue
    
    return bytes(data)

def extract_strings(data, min_len=4):
    """Extract printable ASCII strings from binary data."""
    strings = []
    current = []
    for i, b in enumerate(data):
        if 32 <= b < 127:
            current.append(chr(b))
        else:
            if len(current) >= min_len:
                strings.append(''.join(current))
            current = []
    if len(current) >= min_len:
        strings.append(''.join(current))
    return strings

def main():
    hex_file = '/share/callisto_reborn/calibration_corrompido.hex'
    bin_file = '/share/callisto_reborn/calibration_corrompido.bin'
    txt_file = '/share/callisto_reborn/calibration_strings.txt'
    
    print("=" * 60)
    print("EXTRATOR DE FIRMWARE ARDUINO (INTEL HEX)")
    print("=" * 60)
    
    # Parse HEX
    data = parse_hex(hex_file)
    print(f"\n[OK] Arquivo HEX lido: {hex_file}")
    print(f"[INFO] Total de bytes extraídos: {len(data)} ({len(data)/1024:.1f} KB)")
    
    # Save binary
    with open(bin_file, 'wb') as f:
        f.write(data)
    print(f"[OK] Firmware binário salvo: {bin_file}")
    
    # Extract and save strings
    strings = extract_strings(data, min_len=4)
    print(f"[INFO] Total de strings extraídas: {len(strings)}")
    
    with open(txt_file, 'w', encoding='utf-8') as f:
        for s in strings:
            f.write(s + '\n')
    print(f"[OK] Strings salvas em: {txt_file}")
    
    # Show some interesting strings
    print("\n" + "=" * 60)
    print("STRINGS ENCONTRADAS (amostra):")
    print("=" * 60)
    for s in strings:
        # Skip very long strings and pure hex-looking strings
        if len(s) < 120 and not all(c in '0123456789ABCDEFabcdef \t' for c in s.strip()):
            print(f"  • {s}")
    
    # Also show info about the first bytes (vector table)
    print("\n" + "=" * 60)
    print("TABELA DE VETORES (primeiros 32 bytes):")
    print("=" * 60)
    for i in range(0, min(32, len(data)), 2):
        if i + 1 < len(data):
            word_val = data[i] | (data[i+1] << 8)
            print(f"  Vetor 0x{i:04X}: 0x{word_val:04X} (jmp para 0x{word_val*2:05X})")
    
    # Try to identify the microcontroller
    print("\n" + "=" * 60)
    print("INFORMAÇÕES DO FIRMWARE:")
    print("=" * 60)
    for s in strings:
        if 'Arduino' in s or 'ETHZ' in s or 'Controller' in s or 'Version' in s or 'version' in s:
            print(f"  {s}")

if __name__ == '__main__':
    main()
