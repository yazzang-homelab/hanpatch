// Bounded static-analysis export. No decompiler, patching or runtime verdict.
// @category Hanpatch
// API authority: NationalSecurityAgency/ghidra HeadlessScript.java and
// BinaryLoader.java; https://ghidra.re/ghidra_docs/api/ (Program, MemoryBlock,
// FunctionManager, ReferenceManager, Application).

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;

import ghidra.app.util.headless.HeadlessScript;
import ghidra.framework.Application;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.ReferenceIterator;

public class ExportStaticEvidence extends HeadlessScript {
    // Emit JSON using only the JDK. Quote all control characters and UTF-16
    // surrogate code units; Python rejects unpaired surrogates on receipt.
    private String quote(String value) {
        if (value == null || value.length() > 4096) {
            throw new IllegalArgumentException("Missing or oversized export string");
        }
        StringBuilder result = new StringBuilder("\"");
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c == '"' || c == '\\') {
                result.append('\\').append(c);
            }
            else if (c < 0x20 || Character.isSurrogate(c)) {
                result.append(String.format("\\u%04x", (int) c));
            }
            else {
                result.append(c);
            }
        }
        return result.append('"').toString();
    }

    private String address(Address value) {
        // Offset in the named Ghidra address space, NEVER a file offset.
        // Unsigned hexadecimal preserves high-bit and stack-space addresses.
        return "{\"space\":" + quote(value.getAddressSpace().getName()) +
            ",\"offset\":\"0x" + Long.toUnsignedString(value.getOffset(), 16) + "\"}";
    }

    private int limit(String value) {
        int number = Integer.parseInt(value);
        if (number < 1 || number > 10000) {
            throw new IllegalArgumentException("Export limit must be 1..10000");
        }
        return number;
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length != 3 || currentProgram == null || !isRunningHeadless()) {
            throw new IllegalArgumentException("Expected output path, function limit, reference limit");
        }
        if (!isHeadlessAnalysisEnabled() || analysisTimeoutOccurred()) {
            throw new IllegalStateException("Analysis disabled or timed out; evidence refused");
        }
        int maxFunctions = limit(args[1]);
        int maxReferences = limit(args[2]);
        Path output = Paths.get(args[0]);
        MemoryBlock[] blocks = currentProgram.getMemory().getBlocks();
        if (blocks.length == 0 || blocks.length > 10000) {
            throw new IllegalStateException("Empty or oversized memory block table");
        }
        StringBuilder json = new StringBuilder();
        json.append("{\"schema_version\":1,\"kind\":\"static_analysis\"");
        json.append(",\"ghidra_version\":").append(quote(Application.getApplicationVersion()));
        json.append(",\"language_id\":").append(quote(currentProgram.getLanguageID().toString()));
        json.append(",\"compiler_id\":").append(quote(
            currentProgram.getCompilerSpec().getCompilerSpecID().toString()));
        json.append(",\"executable_format\":").append(quote(currentProgram.getExecutableFormat()));
        json.append(",\"executable_sha256\":").append(quote(currentProgram.getExecutableSHA256()));
        json.append(",\"image_base\":").append(address(currentProgram.getImageBase()));
        json.append(",\"analysis_timed_out\":false,\"memory_blocks\":[");
        for (int i = 0; i < blocks.length; i++) {
            monitor.checkCancelled();
            MemoryBlock block = blocks[i];
            if (i != 0) {
                json.append(',');
            }
            json.append("{\"name\":").append(quote(block.getName()));
            json.append(",\"start\":").append(address(block.getStart()));
            json.append(",\"end\":").append(address(block.getEnd()));
            json.append(",\"size\":").append(block.getSize());
            json.append(",\"read\":").append(block.isRead());
            json.append(",\"write\":").append(block.isWrite());
            json.append(",\"execute\":").append(block.isExecute());
            json.append(",\"initialized\":").append(block.isInitialized()).append('}');
        }
        json.append("],\"functions\":[");
        // getFunctions(true) enumerates non-external functions in address order.
        FunctionIterator functions = currentProgram.getFunctionManager().getFunctions(true);
        int count = 0;
        while (count < maxFunctions && functions.hasNext()) {
            monitor.checkCancelled();
            Function function = functions.next();
            if (count++ != 0) {
                json.append(',');
            }
            json.append("{\"name\":").append(quote(function.getName()));
            json.append(",\"entry\":").append(address(function.getEntryPoint()));
            // A body may be disjoint: do not imply a contiguous start/end span.
            json.append(",\"body_address_count\":").append(function.getBody().getNumAddresses());
            json.append('}');
        }
        json.append("],\"functions_truncated\":").append(functions.hasNext());
        json.append(",\"max_functions\":").append(maxFunctions);
        json.append(",\"references\":[");
        // Ordered references starting at the program's minimum address. This is
        // a bounded database sample, not an exhaustive call graph or discovery.
        ReferenceIterator references = currentProgram.getReferenceManager()
            .getReferenceIterator(currentProgram.getMinAddress());
        count = 0;
        while (count < maxReferences && references.hasNext()) {
            monitor.checkCancelled();
            Reference reference = references.next();
            if (count++ != 0) {
                json.append(',');
            }
            json.append("{\"from\":").append(address(reference.getFromAddress()));
            json.append(",\"to\":").append(address(reference.getToAddress()));
            json.append(",\"type\":").append(quote(reference.getReferenceType().toString()));
            json.append(",\"operand_index\":").append(reference.getOperandIndex()).append('}');
        }
        json.append("],\"references_truncated\":").append(references.hasNext());
        json.append(",\"max_references\":").append(maxReferences).append("}\n");
        monitor.checkCancelled();
        byte[] bytes = json.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > 8 * 1024 * 1024) {
            throw new IllegalStateException("Export exceeds 8 MiB");
        }
        // Last action: exceptions/cancellation above leave no accepting output.
        Files.write(output, bytes, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
    }
}
