// Import declared/observed individual code locations into a temporary analysis DB.
// @category Hanpatch
// API authority: Ghidra_11.4.2_build official sources, also shipped in Base-src.zip
// and SoftwareModeling-src.zip: HeadlessScript, DisassembleCommand,
// PseudoDisassembler, Memory, Listing, SymbolTable. Gson 2.9.0 is bundled in
// Ghidra/Framework/Generic/lib. No mapper rules or runtime claims belong here.

import java.io.ByteArrayInputStream;
import java.io.InputStream;
import java.io.StringReader;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.util.PseudoDisassembler;
import ghidra.app.util.PseudoInstruction;
import ghidra.app.util.headless.HeadlessScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.address.AddressSpace;
import ghidra.program.model.listing.CommentType;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.Listing;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;

public class ImportCodeLocations extends HeadlessScript {
    private static final int MAX_PLAN = 16 * 1024 * 1024;
    private static final int MAX_SOURCE = 512 * 1024 * 1024;
    private static final int MAX_LOCATIONS = 10000;
    private static final int MAX_MAPPINGS = 4096;
    private static final int MAX_INSTRUCTION = 64;
    private int jsonNodes;

    private void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }

    private byte[] readBounded(Path path, int limit) throws Exception {
        require(Files.isRegularFile(path), "Not a regular input file: " + path);
        require(Files.size(path) > 0 && Files.size(path) <= limit,
            "Empty or oversized input: " + path);
        try (InputStream input = Files.newInputStream(path)) {
            byte[] bytes = input.readNBytes(limit + 1);
            require(bytes.length > 0 && bytes.length <= limit, "Input exceeds limit: " + path);
            return bytes;
        }
    }

    private String hex(byte[] bytes) {
        StringBuilder result = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) {
            result.append(Character.forDigit((value & 255) >>> 4, 16));
            result.append(Character.forDigit(value & 15, 16));
        }
        return result.toString();
    }

    private String hash(byte[] bytes) throws Exception {
        return hex(MessageDigest.getInstance("SHA-256").digest(bytes));
    }

    // JsonParser is lenient in bundled Gson. Read strictly, reject duplicates,
    // bound nesting/nodes, and preserve JSON scalar types instead of coercing.
    private JsonElement json(JsonReader reader, int depth) throws Exception {
        require(depth <= 4 && ++jsonNodes <= 250000, "JSON complexity limit exceeded");
        JsonToken token = reader.peek();
        if (token == JsonToken.BEGIN_OBJECT) {
            JsonObject object = new JsonObject();
            reader.beginObject();
            while (reader.hasNext()) {
                String key = reader.nextName();
                require(key.length() <= 64 && !object.has(key), "Invalid or duplicate JSON key");
                object.add(key, json(reader, depth + 1));
            }
            reader.endObject();
            return object;
        }
        if (token == JsonToken.BEGIN_ARRAY) {
            JsonArray array = new JsonArray();
            reader.beginArray();
            while (reader.hasNext()) {
                require(array.size() < MAX_LOCATIONS, "JSON array exceeds limit");
                array.add(json(reader, depth + 1));
            }
            reader.endArray();
            return array;
        }
        if (token == JsonToken.STRING) {
            String value = reader.nextString();
            require(value.length() <= 4096, "JSON string exceeds limit");
            return new JsonPrimitive(value);
        }
        if (token == JsonToken.NUMBER) {
            String number = reader.nextString();
            require(number.matches("0|[1-9][0-9]{0,18}"), "Expected unsigned JSON integer");
            return new JsonPrimitive(new BigDecimal(number));
        }
        if (token == JsonToken.BOOLEAN) {
            return new JsonPrimitive(reader.nextBoolean());
        }
        throw new IllegalArgumentException("Unsupported JSON token: " + token);
    }

    private JsonObject object(JsonElement value, String... keys) {
        require(value != null && value.isJsonObject(), "Expected JSON object");
        JsonObject result = value.getAsJsonObject();
        require(result.keySet().equals(new HashSet<>(Arrays.asList(keys))),
            "Unknown or missing schema fields");
        return result;
    }

    private String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        require(value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isString(),
            "Expected string: " + key);
        return value.getAsString();
    }

    private long integer(JsonObject object, String key) {
        JsonElement value = object.get(key);
        require(value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber(),
            "Expected integer: " + key);
        return value.getAsBigDecimal().longValueExact();
    }

    private String identifier(JsonObject object, String key) {
        String value = string(object, key);
        require(value.matches("[A-Za-z0-9_][A-Za-z0-9_-]{0,127}"), "Invalid identifier: " + key);
        return value;
    }

    private String digest(JsonObject object, String key) {
        String value = string(object, key);
        require(value.matches("[0-9a-f]{64}"), "Invalid SHA-256: " + key);
        return value;
    }

    private long offset(JsonObject object, String key) {
        String value = string(object, key);
        require(value.matches("0x[0-9a-f]{1,16}"), "Invalid hexadecimal address: " + key);
        return Long.parseUnsignedLong(value.substring(2), 16);
    }

    private JsonArray rows(JsonObject object, String key, int max) {
        JsonElement value = object.get(key);
        require(value != null && value.isJsonArray(), "Expected array: " + key);
        JsonArray result = value.getAsJsonArray();
        require(result.size() > 0 && result.size() <= max, "Empty or oversized array: " + key);
        return result;
    }

    private byte[] slice(byte[] source, long offset, long length) {
        require(offset >= 0 && length > 0 && length <= source.length &&
            offset <= source.length - length, "Source byte range out of bounds");
        return Arrays.copyOfRange(source, (int) offset, (int) (offset + length));
    }

    private byte[] memoryBytes(Address start, int size) throws Exception {
        byte[] bytes = new byte[size];
        require(currentProgram.getMemory().getBytes(start, bytes) == size, "Short memory read");
        return bytes;
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        require(args.length == 3 && currentProgram != null && isRunningHeadless(),
            "Expected plan.json, input.bin, receipt.json in headless preScript");
        Path planPath = Paths.get(args[0]);
        Path sourcePath = Paths.get(args[1]);
        Path receiptPath = Paths.get(args[2]);
        require(!Files.exists(receiptPath, LinkOption.NOFOLLOW_LINKS), "Receipt already exists");
        byte[] planBytes = readBounded(planPath, MAX_PLAN);
        byte[] source = readBounded(sourcePath, MAX_SOURCE);
        String sourceHash = hash(source);
        String planHash = hash(planBytes);
        String text = StandardCharsets.UTF_8.newDecoder()
            .onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
            .decode(ByteBuffer.wrap(planBytes)).toString();
        JsonObject plan;
        try (JsonReader reader = new JsonReader(new StringReader(text))) {
            reader.setLenient(false);
            plan = object(json(reader, 0), "schema_version", "kind", "adapter", "adapter_version",
                "source_sha256", "provenance", "mappings", "locations");
            require(reader.peek() == JsonToken.END_DOCUMENT, "Trailing JSON content");
        }
        require(integer(plan, "schema_version") == 1 &&
            string(plan, "kind").equals("code_location_plan") &&
            integer(plan, "adapter_version") == 1, "Unknown plan schema/version");
        identifier(plan, "adapter"); // Opaque provenance, not a platform dispatch.
        String provenance = string(plan, "provenance");
        require(provenance.equals("declared") || provenance.equals("observed"), "Invalid provenance");
        require(sourceHash.equals(digest(plan, "source_sha256")) &&
            sourceHash.equals(currentProgram.getExecutableSHA256()), "Source/program SHA-256 mismatch");
        JsonArray mappings = rows(plan, "mappings", MAX_MAPPINGS);
        JsonArray locations = rows(plan, "locations", MAX_LOCATIONS);
        Memory memory = currentProgram.getMemory();
        Map<String, MemoryBlock> blocks = new HashMap<>();
        Map<String, Long> fileOffsets = new HashMap<>();
        long totalMapped = 0;
        for (JsonElement element : mappings) {
            monitor.checkCancelled();
            JsonObject row = object(element, "space", "start", "file_offset", "size", "sha256", "create");
            String spaceName = identifier(row, "space");
            require(!blocks.containsKey(spaceName), "Duplicate mapping space");
            long startOffset = offset(row, "start");
            long fileOffset = integer(row, "file_offset");
            long size = integer(row, "size");
            require(size > 0 && size <= MAX_SOURCE && totalMapped <= MAX_SOURCE - size,
                "Mapping size limit exceeded");
            totalMapped += size;
            String expectedHash = digest(row, "sha256");
            byte[] backing = slice(source, fileOffset, size);
            require(hash(backing).equals(expectedHash), "Mapping source hash mismatch");
            JsonElement createValue = row.get("create");
            require(createValue.isJsonPrimitive() && createValue.getAsJsonPrimitive().isBoolean(),
                "Expected boolean create");
            boolean create = createValue.getAsBoolean();
            AddressSpace space = currentProgram.getAddressFactory().getAddressSpace(spaceName);
            MemoryBlock block;
            if (create) {
                require(space == null && memory.getBlock(spaceName) == null, "Overlay name collision");
                AddressSpace base = currentProgram.getAddressFactory().getDefaultAddressSpace();
                require(!base.isOverlaySpace() && base.isMemorySpace() && base.getAddressableUnitSize() == 1,
                    "Expected byte-addressed physical default space");
                Address start = base.getAddress(startOffset);
                start.addNoWrap(size - 1);
                try (InputStream input = new ByteArrayInputStream(backing)) {
                    block = memory.createInitializedBlock(spaceName, start, input, size, monitor, true);
                }
                require(block.getStart().getAddressSpace().isOverlaySpace(), "Overlay was not created");
                block.setRead(true);
                block.setWrite(false);
                block.setExecute(true);
            }
            else {
                require(space != null && space.isMemorySpace() && space.getAddressableUnitSize() == 1,
                    "Missing or non-byte-addressed mapping space");
                block = memory.getBlock(space.getAddress(startOffset));
            }
            require(block != null && block.isInitialized() && block.getSize() == size &&
                block.getStart().getOffset() == startOffset &&
                block.getStart().getAddressSpace().getName().equals(spaceName),
                "Actual mapping space/start/size mismatch");
            require(hash(memoryBytes(block.getStart(), (int) size)).equals(expectedHash),
                "Mapping memory hash mismatch");
            blocks.put(spaceName, block);
            fileOffsets.put(spaceName, fileOffset);
        }

        Listing listing = currentProgram.getListing();
        PseudoDisassembler decoder = new PseudoDisassembler(currentProgram);
        Set<String> ids = new HashSet<>();
        AddressSet imported = new AddressSet();
        JsonArray receipts = new JsonArray();
        for (JsonElement element : locations) {
            monitor.checkCancelled();
            JsonObject row = object(element, "id", "space", "offset", "file_offset", "bytes");
            String id = string(row, "id");
            require(id.matches("[A-Za-z_][A-Za-z0-9_]{0,63}"), "Invalid location id");
            require(ids.add(id), "Duplicate location id");
            String spaceName = identifier(row, "space");
            MemoryBlock block = blocks.get(spaceName);
            require(block != null, "Location has no declared mapping");
            Address start = block.getStart().getAddressSpace().getAddress(offset(row, "offset"));
            String expectedHex = string(row, "bytes");
            require(expectedHex.matches("(?:[0-9a-f]{2}){1," + MAX_INSTRUCTION + "}"),
                "Invalid instruction bytes");
            int length = expectedHex.length() / 2;
            Address end = start.addNoWrap(length - 1);
            require(block.contains(start) && block.contains(end), "Location crosses mapping boundary");
            long fileOffset = integer(row, "file_offset");
            require(fileOffset == fileOffsets.get(spaceName) + start.subtract(block.getStart()),
                "Location file offset disagrees with mapping");
            byte[] expected = slice(source, fileOffset, length);
            require(hex(expected).equals(expectedHex) && Arrays.equals(expected, memoryBytes(start, length)),
                "Location source/memory bytes mismatch");
            require(!imported.intersects(start, end) && listing.isUndefined(start, end),
                "Location overlaps existing instruction/defined data or another location");
            String label = "hp_" + id;
            require(currentProgram.getSymbolTable().getGlobalSymbols(label).isEmpty(), "Label collision");
            PseudoInstruction decoded = decoder.disassemble(start);
            require(decoded != null && decoded.getLength() == length && decoded.getDelaySlotDepth() == 0 &&
                !decoded.isInDelaySlot(), "Invalid instruction, length mismatch, or unsupported delay slot");
            long before = listing.getNumInstructions();
            DisassembleCommand command = new DisassembleCommand(start, new AddressSet(start, end), false);
            command.enableCodeAnalysis(false);
            require(command.applyTo(currentProgram, monitor), "Disassembly failed: " + command.getStatusMsg());
            Instruction instruction = listing.getInstructionAt(start);
            require(instruction != null && instruction.getLength() == length &&
                listing.getNumInstructions() == before + 1 &&
                instruction.getMnemonicString().equals(decoded.getMnemonicString()) &&
                Arrays.equals(instruction.getBytes(), expected), "Disassembly did not define exactly expected instruction");
            currentProgram.getSymbolTable().createLabel(start, label, SourceType.USER_DEFINED);
            String comment = listing.getComment(CommentType.PRE, start);
            String provenanceComment = label + " code_location_plan provenance=" + provenance +
                " plan_sha256=" + planHash;
            listing.setComment(start, CommentType.PRE,
                comment == null ? provenanceComment : comment + "\n" + provenanceComment);
            // Arbitrary instruction locations are not function/external entry points.
            // Later auto-analysis references are static deductions, not observations.
            imported.add(start, end);
            JsonObject receipt = new JsonObject();
            receipt.addProperty("id", id);
            receipt.addProperty("space", spaceName);
            receipt.addProperty("offset", "0x" + Long.toUnsignedString(start.getOffset(), 16));
            receipt.addProperty("bytes", hex(instruction.getBytes()));
            receipt.addProperty("mnemonic", instruction.getMnemonicString());
            receipts.add(receipt);
        }
        require(receipts.size() == locations.size(), "Incomplete location import");
        JsonObject receipt = new JsonObject();
        receipt.addProperty("schema_version", 1);
        receipt.addProperty("kind", "code_locations_import");
        receipt.addProperty("source_sha256", sourceHash);
        receipt.addProperty("plan_sha256", planHash);
        receipt.add("locations", receipts);
        byte[] output = (receipt.toString() + "\n").getBytes(StandardCharsets.UTF_8);
        require(output.length <= MAX_PLAN, "Receipt exceeds size limit");
        monitor.checkCancelled();
        // Never overwrite input or an old receipt. No accepting output on import failure.
        // A low-level write failure removes only the file created by this invocation.
        boolean created = false;
        try {
            try (java.io.OutputStream out = Files.newOutputStream(receiptPath,
                    StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
                created = true;
                out.write(output);
                out.flush();
            }
        }
        catch (Exception failure) {
            if (created) {
                try {
                    Files.deleteIfExists(receiptPath);
                }
                catch (Exception cleanupFailure) {
                    failure.addSuppressed(cleanupFailure);
                }
            }
            throw failure;
        }
    }
}
