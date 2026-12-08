'use strict';

// Canon-native PF3 compiler acceptance agent.
//
// The application never builds or replaces a camera-registration carrier.
// EOS Utility opens the selected PF3, EdsCFParse chooses the representation
// required by the connected camera, and EDSDK sends Canon's original buffer.
// The only mutation is inside EdsCFParse while it is compiling the exact PF3
// armed by Canon Style Studio: arbitrary 33^3 tables are fed through Canon's
// own grid conversion functions instead of being normalized to the base style.

let seq = 0;
let readySent = false;
let compilerHooked = false;
let compilerHookFailed = false;
let edsHooked = false;
let edsReplacement = null;
let armed = false;
let armedSlot = 0;
let armedPf3Path = '';
let armedName = 'PICTURE STYLE';
let capturedCameraId = null;
let capturedDescriptor = null;
let validationSeq = 0;
let lastValidatedCompile = null;
let lastValidatedOutput = null;
let lastCompilerValidation = null;

// Read-only observation mode (stage-4 preparation). When observeOnly is true no
// compiler output is ever mutated: dense17/dense10/auxiliary/full33 acceptance
// corrections are skipped entirely (0-byte modification) and only diagnostic
// events are emitted. blockWritesInObserveOnly additionally rejects the camera
// 0x01000203 transport before Canon's original call. Both default to the normal
// armed workflow being fully preserved (observeOnly === false).
let observeOnly = false;
let blockWritesInObserveOnly = true;
let acceptanceVariants = null;
let acceptanceVtableVerified = null;
// EdsCfp* exports are stdcall on x86 (ia32). Declaring the ABI explicitly keeps
// the NativeFunction stack discipline correct on 32-bit EOS Utility 3.
const CFP_ABI = Process.arch === 'ia32' ? 'stdcall' : 'default';

const targetRefs = Object.create(null);
const activeCompilerCalls = Object.create(null);
const internalOverrideThreads = Object.create(null);

const PF3_DENSE_TABLE_SIZE = 215628;
const PF3_DENSE_TABLE_HEADER = 6;
const FULL33_NODE_COUNT = 33 * 33 * 33;
const FULL33_PROPERTY_SIZE = FULL33_NODE_COUNT * 3 * 2;
const FULL33_HEADER_SIZE = 372;
const FULL33_PROPERTY_OFFSETS = [FULL33_HEADER_SIZE, FULL33_HEADER_SIZE + FULL33_PROPERTY_SIZE];

// Diagnostic labels only. Carrier size never selects a builder: the buffer is
// produced and sent unchanged by Canon's own EOS Utility/EdsCFParse/EDSDK path.
const KNOWN_CARRIER_OBSERVATIONS = [
  { id: 'observed-8164', sizes: [8164] },
  { id: 'observed-8168', sizes: [8168] },
  { id: 'observed-8528', sizes: [8528] },
  { id: 'observed-16720', sizes: [16720] },
  { id: 'observed-16744-16752', sizes: [16744, 16752] },
  { id: 'observed-78980', sizes: [78980] },
  { id: 'observed-83076', sizes: [83076] },
  { id: 'observed-431616', sizes: [431616] }
];

function emit(o, data) {
  o.seq = ++seq;
  o.ts = Date.now();
  send(o, data || null);
}

function ex(m, n) {
  try {
    return m.enumerateExports().find(e => e.type === 'function' && e.name === n) || null;
  } catch (_) {
    return null;
  }
}

function hexToBytes(value) {
  const hex = String(value || '').replace(/\s/g, '');
  if (!/^[0-9a-fA-F]*$/.test(hex) || (hex.length % 2) !== 0) throw new Error('invalid hexadecimal payload');
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
  return out;
}

function bytesToHex(value) {
  const bytes = value instanceof Uint8Array ? value : new Uint8Array(value);
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += bytes[i].toString(16).padStart(2, '0');
  return out;
}

function readBytes(pointer, size) {
  if (pointer.isNull() || size <= 0 || size > 1048576) throw new Error('invalid native buffer');
  return new Uint8Array(pointer.readByteArray(size));
}

function bytesEqual(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

function copyToMemory(bytes) {
  const memory = Memory.alloc(bytes.length);
  memory.writeByteArray(bytes);
  return memory;
}

function pointerKey(value) {
  return value.toString();
}

function normalizePath(value) {
  let text = String(value || '').trim().replace(/\//g, '\\');
  if (text.substring(0, 4) === '\\\\?\\') text = text.substring(4);
  return text.toLowerCase();
}

function readNativePath(value) {
  if (!value || value.isNull()) return '';
  try { return value.readUtf8String() || ''; } catch (_) {}
  try { return value.readAnsiString() || ''; } catch (_) {}
  return '';
}

function sameArmedPath(value) {
  return armed && normalizePath(value) === normalizePath(armedPf3Path);
}

function detectCarrierFamily(size) {
  for (const family of KNOWN_CARRIER_OBSERVATIONS) {
    if (family.sizes.indexOf(size) >= 0) return { id: family.id, known: true };
  }
  return { id: 'observed-new-' + size, known: false };
}

function compilerApi() {
  const module = Process.getModuleByName('EdsCFParse.dll');
  const initializeExport = ex(module, 'EdsCfpInitialize');
  const createExport = ex(module, 'EdsCfpCreateRef');
  const setExport = ex(module, 'EdsCfpSetPropertyData');
  const sizeExport = ex(module, 'EdsCfpGetPropertySize');
  const getExport = ex(module, 'EdsCfpGetPropertyData');
  const releaseExport = ex(module, 'EdsCfpRelease');
  if (!initializeExport || !createExport || !setExport || !sizeExport || !getExport || !releaseExport) {
    throw new Error('Required EdsCFParse exports not found');
  }
  return {
    module: module,
    Initialize: new NativeFunction(initializeExport.address, 'uint32', [], CFP_ABI),
    Create: new NativeFunction(createExport.address, 'uint32', ['pointer', 'uint32', 'uint32', 'pointer'], CFP_ABI),
    Set: new NativeFunction(setExport.address, 'uint32', ['pointer', 'uint32', 'uint32', 'uint32', 'pointer'], CFP_ABI),
    GetSize: new NativeFunction(sizeExport.address, 'uint32', ['pointer', 'uint32', 'uint32', 'pointer', 'pointer'], CFP_ABI),
    Get: new NativeFunction(getExport.address, 'uint32', ['pointer', 'uint32', 'uint32', 'uint32', 'pointer'], CFP_ABI),
    Release: new NativeFunction(releaseExport.address, 'uint32', ['pointer'], CFP_ABI)
  };
}

function compilePf3(path, cameraIdHex, descriptorHex) {
  lastCompilerValidation = null;
  const api = compilerApi();
  const rcInitialize = api.Initialize();
  if (rcInitialize !== 0 && rcInitialize !== 2) {
    return [{ ok: false, rcInitialize: rcInitialize }, new ArrayBuffer(0)];
  }
  const pathMemory = Memory.allocUtf8String(String(path));
  const outRef = Memory.alloc(Process.pointerSize);
  outRef.writePointer(ptr(0));
  const rcCreate = api.Create(pathMemory, 2, 0, outRef);
  const ref = outRef.readPointer();
  if (rcCreate !== 0 || ref.isNull()) {
    return [{ ok: false, rcInitialize: rcInitialize, rcCreate: rcCreate }, new ArrayBuffer(0)];
  }
  const cameraId = hexToBytes(cameraIdHex);
  const descriptor = hexToBytes(descriptorHex);
  const rcId = api.Set(ref, 0x01000001, 0, cameraId.length, copyToMemory(cameraId));
  const rcDescriptor = api.Set(ref, 0x01000210, 0, descriptor.length, copyToMemory(descriptor));
  const dataType = Memory.alloc(4); dataType.writeU32(0);
  const dataSize = Memory.alloc(4); dataSize.writeU32(0);
  const rcSize = api.GetSize(ref, 0x01000203, 0, dataType, dataSize);
  const outputSize = dataSize.readU32();
  let rcGet = 0xffffffff;
  let data = new ArrayBuffer(0);
  if (rcSize === 0 && outputSize > 0 && outputSize <= 1048576) {
    const output = Memory.alloc(outputSize);
    output.writeByteArray(new Uint8Array(outputSize));
    rcGet = api.Get(ref, 0x01000203, 0, outputSize, output);
    if (rcGet === 0) data = output.readByteArray(outputSize);
  }
  const rcRelease = api.Release(ref);
  const validation = lastCompilerValidation ? Object.assign({}, lastCompilerValidation) : null;
  return [{
    ok: rcCreate === 0 && rcId === 0 && rcDescriptor === 0 && rcSize === 0 && rcGet === 0,
    rcInitialize: rcInitialize, rcCreate: rcCreate, rcId: rcId, rcDesc: rcDescriptor,
    rcSize: rcSize, rcGet: rcGet, rcRelease: rcRelease,
    outputSize: outputSize, outputType: dataType.readU32(), acceptanceHook: validation
  }, data];
}

// Resolve internal compiler functions by semantic byte signatures. Fixed DLL
// size and fixed RVAs are intentionally not used: a Canon update may move the
// same implementation. Wildcards (??) are permitted only for call/jump rel32
// displacements and absolute-address operands, never for register-selecting
// opcode bytes. Each symbol carries one strict signature per known Canon build;
// exactly one variant may match exactly once (all others zero) or the resolver
// fails closed. semantic-signatures-v2 replaces the single-pattern v1 resolver.
const ACCEPTANCE_SIGNATURES = {
  dense17Builder: {
    label: '17-node grid builder',
    variants: [{
      id: 'shared', adj: -0xc2,
      pattern: 'c7 07 03 00 00 00 50 56 8b cb c7 47 04 11 00 00 00 c7 47 08 98 cc 01 00 c7 47 0c 02 00 00 00'
    }]
  },
  dense10Builder: {
    label: '10-node grid builder',
    variants: [{
      id: 'shared', adj: 0,
      pattern: '55 8b ec b8 10 58 00 00 e8 ?? ?? ?? ?? a1 ?? ?? ?? ?? 33 c5 89 45 fc 53 8b 5d 0c 56 57 8b f1'
    }]
  },
  readDenseGrid: {
    label: 'dense PF3 grid reader',
    variants: [{
      id: 'shared', adj: 0,
      pattern: '55 8b ec 33 c0 83 7d 08 01 53 0f 95 c0 57 05 70 10 00 00 50 e8 ?? ?? ?? ?? 8b f8 85 ff 74 39'
    }]
  },
  denseGridToIntermediate: {
    label: 'Canon generic grid converter',
    variants: [{
      id: 'shared', adj: 0,
      pattern: '55 8b ec a1 ?? ?? ?? ?? 85 c0 74 03 5d ff e0 5d c3 cc cc cc cc cc cc cc cc cc cc cc cc cc cc cc 55 8b ec a1 ?? ?? ?? ?? 85 c0 74 49 ff 75 48'
    }]
  },
  auxiliaryBuilder: {
    label: 'auxiliary grid builder',
    variants: [{
      id: 'shared', adj: 0,
      pattern: '55 8b ec b8 14 50 00 00 e8 ?? ?? ?? ?? a1 ?? ?? ?? ?? 33 c5 89 45 fc 53 56 57 68 d4 5d 00 00 8b f1'
    }]
  },
  convertGrid33ForCamera: {
    label: '33-grid camera converter',
    variants: [
      // 3.19.x: `mov esi, ecx` (8b f1). 3.21.x: `mov edi, ecx` (8b f9). Only the
      // register-selecting byte changed; the tail cmp against 0x80000234 anchors
      // both so each matches exactly once in its own build and zero in the other.
      { id: 'v3_19', adj: 0,
        pattern: '55 8b ec b8 d0 4c 00 00 e8 ?? ?? ?? ?? a1 ?? ?? ?? ?? 33 c5 89 45 fc 53 56 57 8b f1 c7 85 30 b3 ff ff 00 00 00 00 e8 ?? ?? ?? ?? 8b d8 81 fb 34 02 00 80' },
      { id: 'v3_21', adj: 0,
        pattern: '55 8b ec b8 d0 4c 00 00 e8 ?? ?? ?? ?? a1 ?? ?? ?? ?? 33 c5 89 45 fc 53 56 57 8b f9 c7 85 30 b3 ff ff 00 00 00 00 e8 ?? ?? ?? ?? 8b d8 81 fb 34 02 00 80' }
    ]
  },
  readCompactGrid: {
    label: 'compact grid reader',
    variants: [{
      id: 'shared', adj: 0,
      pattern: '55 8b ec 33 c0 83 7d 08 01 0f 95 c0 8d 04 c5 22 10 00 00 50 e8 ?? ?? ?? ?? 85 c0 74 1a 6a 00 68 00 10 00 00'
    }]
  },
  setInternalProperty: {
    label: 'internal property writer',
    variants: [
      // 3.19.x: the byte-order helper is a separate thiscall callee, so the
      // dispatcher body begins `55 8b ec 56`. 3.21.x inlined that helper, so the
      // same function begins `55 8b ec 53 56 57` and compares esi against the
      // cached size before the jump table. Each matches once only in its build.
      { id: 'v3_19', adj: 0,
        pattern: '55 8b ec 56 ff 75 08 be 50 00 00 00 e8 ?? ?? ?? ?? 85 c0 74 16 ff 75 14 8b c8 ff 75 0c ff 75 10 e8 ?? ?? ?? ?? 84 c0 74 09' },
      { id: 'v3_21', adj: 0,
        pattern: '55 8b ec 53 56 57 ff 75 08 be 50 00 00 00 e8 ?? ?? ?? ?? 8b f8 85 ff 0f 84 ?? ?? ?? ?? 8b 47 14 8b 75 0c 85 c0 74 16 3b f0 0f 8f' }
    ]
  }
};

// The call from auxiliaryBuilder into setInternalProperty, as an independent
// cross-check of the resolved address via its rel32 target. The trailing e8 is
// the call opcode; the rel32 follows it. This exact push sequence (slot 0x1f02,
// size 0x1000) is unique in both builds and lives inside auxiliaryBuilder.
const SETPROP_CALL_ANCHOR = '6a 01 6a 00 8d 85 1c b1 ff ff 8b ce 50 68 00 10 00 00 68 02 1f 00 00 e8';

function inModule(module, address) {
  return address.compare(module.base) >= 0 && address.compare(module.base.add(module.size)) < 0;
}

function resolveSymbol(module, name) {
  const spec = ACCEPTANCE_SIGNATURES[name];
  const matched = [];
  for (const variant of spec.variants) {
    const hits = Memory.scanSync(module.base, module.size, variant.pattern);
    for (const hit of hits) matched.push({ variant: variant, address: hit.address.add(variant.adj || 0) });
  }
  if (matched.length !== 1) {
    throw new Error('Unsupported EdsCFParse semantic signature for ' + spec.label + ': ' + matched.length + ' matches');
  }
  const resolved = matched[0];
  if (!inModule(module, resolved.address)) {
    throw new Error('Resolved EdsCFParse address is outside the module for ' + spec.label);
  }
  return { address: resolved.address, variantId: resolved.variant.id };
}

function resolveAcceptanceSymbols(module) {
  const symbols = {};
  const variants = {};
  for (const name of Object.keys(ACCEPTANCE_SIGNATURES)) {
    const resolved = resolveSymbol(module, name);
    symbols[name] = resolved.address;
    variants[name] = resolved.variantId;
  }

  // Independent cross-check: the auxiliaryBuilder call site must resolve, via
  // its own rel32, to the same setInternalProperty address, and must itself sit
  // inside auxiliaryBuilder. This defends against a coincidental prologue match.
  const anchorHits = Memory.scanSync(module.base, module.size, SETPROP_CALL_ANCHOR);
  if (anchorHits.length !== 1) {
    throw new Error('Unsupported EdsCFParse semantic signature for setInternalProperty call anchor: ' + anchorHits.length + ' matches');
  }
  const callOpcode = anchorHits[0].address.add(23);
  if (callOpcode.readU8() !== 0xe8) {
    throw new Error('setInternalProperty call anchor did not end in a rel32 call');
  }
  const anchorTarget = callOpcode.add(5).add(callOpcode.add(1).readS32());
  if (!anchorTarget.equals(symbols.setInternalProperty)) {
    throw new Error('setInternalProperty call-anchor target 0x' + anchorTarget.sub(module.base).toString(16) +
      ' does not match the resolved writer 0x' + symbols.setInternalProperty.sub(module.base).toString(16));
  }
  const auxStart = symbols.auxiliaryBuilder;
  if (callOpcode.compare(auxStart) < 0 || callOpcode.compare(auxStart.add(0x400)) >= 0) {
    throw new Error('setInternalProperty call anchor is not located inside auxiliaryBuilder');
  }

  const vtableVerified = verifyVtable(module, symbols);
  return { symbols: symbols, variants: variants, vtableVerified: vtableVerified };
}

// Confirm the three acceptance functions occupy their expected C++ vtable slots
// (4 = dense17, 5 = auxiliary, 8 = cg33) in a read-only data range. The vtable
// stores absolute, relocated pointers, so the expected value is module.base+RVA.
// Fails closed if no read-only vtable carries all three in the right slots.
function pointerToPattern(value) {
  const bytes = new Uint8Array(Process.pointerSize);
  const temp = Memory.alloc(Process.pointerSize);
  temp.writePointer(value);
  temp.readByteArray(Process.pointerSize);
  for (let i = 0; i < Process.pointerSize; i++) bytes[i] = temp.add(i).readU8();
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += (i ? ' ' : '') + bytes[i].toString(16).padStart(2, '0');
  return out;
}

function verifyVtable(module, symbols) {
  const dense17Ptr = symbols.dense17Builder;
  const auxPtr = symbols.auxiliaryBuilder;
  const cg33Ptr = symbols.convertGrid33ForCamera;
  const needle = pointerToPattern(dense17Ptr);
  const hits = Memory.scanSync(module.base, module.size, needle);
  for (const hit of hits) {
    const slot4 = hit.address;
    const vtableBase = slot4.sub(16);
    if (vtableBase.compare(module.base) < 0) continue;
    const range = Process.findRangeByAddress(slot4);
    // A genuine vtable lives in read-only, non-executable data (.rdata).
    if (!range || range.protection.indexOf('r') < 0 || range.protection.indexOf('x') >= 0) continue;
    try {
      if (slot4.add(4).readPointer().equals(auxPtr) && slot4.add(16).readPointer().equals(cg33Ptr)) {
        return { verified: true, vtableRva: vtableBase.sub(module.base).toString(), range: range.protection };
      }
    } catch (_) {}
  }
  throw new Error('EdsCFParse acceptance vtable (slots 4/5/8 dense17/aux/cg33) could not be verified');
}

function newValidation(refKey) {
  return {
    id: ++validationSeq,
    refKey: refKey,
    dense17: [], dense10: [], full33: [], auxiliary: [], errors: [],
    outputSize: 0, startedAt: Date.now(), completed: false
  };
}

function currentValidation() {
  return activeCompilerCalls[String(Process.getCurrentThreadId())] || null;
}

function startCompilerCall(ref, operation, requestedSize) {
  const key = pointerKey(ref);
  const state = targetRefs[key];
  if (!state) return null;
  // A result from an earlier compile must never authorize a concurrent or
  // subsequent camera write while Canon is producing a new result.
  lastValidatedCompile = null;
  lastValidatedOutput = null;
  // GetPropertyData receives a fresh context so only conversions performed
  // while producing the captured output buffer can validate that buffer.
  // Evidence from GetPropertySize must never bleed into the data generation.
  if (operation === 'size' || operation === 'data' || !state.validation || state.validation.completed) {
    state.validation = newValidation(key);
  }
  state.validation.operation = operation;
  if (requestedSize) state.validation.outputSize = requestedSize;
  activeCompilerCalls[String(Process.getCurrentThreadId())] = state.validation;
  return state.validation;
}

function endCompilerCall(context) {
  if (!context) return;
  const thread = String(Process.getCurrentThreadId());
  if (activeCompilerCalls[thread] === context) delete activeCompilerCalls[thread];
}

function summarizeValidation(context) {
  const dense17Indices = context.dense17.filter(item => item.applied).map(item => item.index);
  const dense10Indices = context.dense10.filter(item => item.applied).map(item => item.index);
  const full33Indices = context.full33.filter(item => item.applied).map(item => item.index);
  const dense17Seen = context.dense17.length > 0;
  const dense10Seen = context.dense10.length > 0;
  const stockCanonDirectPath = !dense17Seen && !dense10Seen;
  // Canon's direct legacy compiler paths were compared with five independent
  // 33^3 vectors. 16720 and direct 16752 contain the same two exact 8192-byte
  // blocks as the physically validated 16744 path; 8528 is Canon's single-block
  // representation and reacts to all five vectors. No EDSDK carrier is built.
  const legacyDirectSizes = [8528, 16720, 16744, 16752];
  const validatedLegacyDirect = stockCanonDirectPath && legacyDirectSizes.indexOf(context.outputSize) >= 0;
  const directFull33Payload = stockCanonDirectPath && context.outputSize === 431616;
  const full33Valid = directFull33Payload &&
    full33Indices.indexOf(1) >= 0 && full33Indices.indexOf(2) >= 0;
  const selectedDenseValid = stockCanonDirectPath ? (validatedLegacyDirect || full33Valid) : dense17Seen
    ? dense17Indices.indexOf(1) >= 0 && dense17Indices.indexOf(2) >= 0
    : dense10Seen && dense10Indices.indexOf(1) >= 0 && dense10Indices.indexOf(2) >= 0;
  const auxiliarySeen = context.auxiliary.length > 0;
  const auxiliaryApplied = !auxiliarySeen || context.auxiliary.some(item => item.applied);
  const errors = context.errors.concat(
    context.dense17.concat(context.dense10, context.full33, context.auxiliary)
      .filter(item => item.error).map(item => item.error)
  );
  return {
    version: 3,
    mode: 'in-place-canon-compiler-acceptance',
    targetRef: context.refKey,
    outputSize: context.outputSize,
    compilerPath: stockCanonDirectPath
      ? (full33Valid ? 'canon-full33-direct'
        : (validatedLegacyDirect ? 'validated-legacy-direct-' + context.outputSize
          : (directFull33Payload ? 'unvalidated-direct-full33' : 'unvalidated-no-grid-conversion')))
      : (dense17Seen ? 'canon-17-node' : 'canon-10-node'),
    acceptanceMutationRequired: !stockCanonDirectPath || full33Valid,
    compilerGridPathSeen: dense17Seen || dense10Seen || context.full33.length > 0,
    validatedLegacyDirect: validatedLegacyDirect,
    legacyDirectSize: validatedLegacyDirect ? context.outputSize : null,
    directFull33Payload: directFull33Payload,
    full33IndicesApplied: full33Indices,
    dense17BuilderSeen: dense17Seen,
    dense17IndicesApplied: dense17Indices,
    dense10BuilderSeen: dense10Seen,
    dense10IndicesApplied: dense10Indices,
    auxiliaryBuilderSeen: auxiliarySeen,
    auxiliaryApplied: auxiliaryApplied,
    errors: errors,
    ok: selectedDenseValid && auxiliaryApplied && errors.length === 0
  };
}

function readPf3DenseTable(GetPropertyData, ref, property) {
  const memory = Memory.alloc(PF3_DENSE_TABLE_SIZE);
  memory.writeByteArray(new Uint8Array(PF3_DENSE_TABLE_SIZE));
  const rc = GetPropertyData(ref, property, 0, PF3_DENSE_TABLE_SIZE, memory);
  if (rc !== 0) throw new Error('Could not read PF3 dense table 0x' + property.toString(16) + ': ' + rc);
  if (memory.readU16() !== 12 || memory.add(2).readU16() !== 3 || memory.add(4).readU16() !== 33) {
    throw new Error('PF3 dense table 0x' + property.toString(16) + ' has an invalid 12-bit RGB 33^3 header');
  }
  return new Uint8Array(memory.add(PF3_DENSE_TABLE_HEADER).readByteArray(FULL33_PROPERTY_SIZE));
}

function encodeFull33Planar(table) {
  if (!table || table.length !== FULL33_PROPERTY_SIZE) throw new Error('Invalid PF3 dense table payload');
  const output = new Uint8Array(FULL33_PROPERTY_SIZE);
  const planeBytes = FULL33_NODE_COUNT * 2;
  for (let node = 0; node < FULL33_NODE_COUNT; node++) {
    for (let channel = 0; channel < 3; channel++) {
      const sourceOffset = (node * 3 + channel) * 2;
      const value = table[sourceOffset] | (table[sourceOffset + 1] << 8);
      if (value > 4095) throw new Error('PF3 dense table contains a value above 12-bit range');
      // Canon's full33 representation is planar RGB at 0..32768. Identity and
      // PSE-authored Emerald vectors agree with this conversion within the
      // unavoidable <=5-level error introduced by the source's 12-bit grid.
      const scaled = Math.floor((value * 32768 + 2047) / 4095);
      const targetOffset = channel * planeBytes + node * 2;
      output[targetOffset] = scaled & 0xff;
      output[targetOffset + 1] = (scaled >>> 8) & 0xff;
    }
  }
  return output;
}

function applyFull33Tables(GetPropertyData, ref, output) {
  const records = [];
  for (let index = 1; index <= 2; index++) {
    const item = { index: index, applied: false };
    try {
      const property = index === 1 ? 0x40001070 : 0x40001071;
      const source = readPf3DenseTable(GetPropertyData, ref, property);
      const encoded = encodeFull33Planar(source);
      output.add(FULL33_PROPERTY_OFFSETS[index - 1]).writeByteArray(encoded);
      item.property = '0x' + property.toString(16);
      item.offset = FULL33_PROPERTY_OFFSETS[index - 1];
      item.size = encoded.length;
      item.applied = true;
    } catch (error) {
      item.error = String(error);
    }
    records.push(item);
  }
  return records;
}

function installAcceptanceHooks(module, symbols) {
  const ReadDenseGrid = new NativeFunction(
    symbols.readDenseGrid, 'uint32', ['pointer', 'uint32', 'pointer'], 'thiscall'
  );
  const DenseGridToIntermediate = new NativeFunction(
    symbols.denseGridToIntermediate, 'void', ['pointer', 'uint32', 'uint32', 'pointer']
  );
  const ConvertGrid33ForCamera = new NativeFunction(
    symbols.convertGrid33ForCamera, 'uint32', ['pointer'], 'thiscall'
  );
  const ReadCompactGrid = new NativeFunction(
    symbols.readCompactGrid, 'uint32', ['pointer', 'uint32', 'pointer'], 'thiscall'
  );
  const SetInternalProperty = new NativeFunction(
    symbols.setInternalProperty, 'uint32',
    ['pointer', 'uint32', 'uint32', 'pointer', 'uint32', 'uint32'], 'thiscall'
  );

  // DenseGridToIntermediate (0x468e0) is a thunk: `push ebp; mov ebp,esp;
  // mov eax,[GLOBAL]; test eax,eax; je .; jmp eax`. The dispatch target is a
  // pointer in a .data global filled by EdsCfpInitialize via
  // LoadLibrary("MLib.dll")+GetProcAddress("MLIBcreateCustomMLDataEX"). Opcode
  // 0xa1 (mov eax, moffs32) sits at +3 and the global's absolute address at +4.
  // Before DllMain-time initialisation the global is 0, so a guard that refuses
  // a null or out-of-MLib dispatch target is mandatory and fails closed.
  const dgi = symbols.denseGridToIntermediate;
  if (dgi.add(3).readU8() !== 0xa1) {
    throw new Error('DenseGridToIntermediate dispatcher does not begin with mov eax, moffs32 (0xa1)');
  }
  const denseDispatcherGlobal = ptr(dgi.add(4).readU32());
  function denseDispatcherReady() {
    try {
      const fn = denseDispatcherGlobal.readPointer();
      if (fn.isNull()) return false;
      const mlib = Process.findModuleByName('MLib.dll');
      if (!mlib) return false;
      return fn.compare(mlib.base) >= 0 && fn.compare(mlib.base.add(mlib.size)) < 0;
    } catch (_) {
      return false;
    }
  }

  Interceptor.attach(symbols.dense17Builder, {
    onEnter(args) {
      this.validation = currentValidation();
      if (!this.validation) return;
      this.self = this.context.ecx;
      this.gridIndex = args[0].toUInt32();
      this.output = args[1];
    },
    onLeave(returnValue) {
      if (!this.validation) return;
      const item = { index: this.gridIndex, originalResult: returnValue.toUInt32(), applied: false };
      const thread = String(Process.getCurrentThreadId());
      // Observe-only mode performs 0-byte modification: record that the builder
      // path ran and leave Canon's own result untouched.
      if (observeOnly) {
        item.observed = true;
      } else if (!denseDispatcherReady()) {
        item.error = 'DenseGridToIntermediate dispatcher not initialized';
      } else if (!internalOverrideThreads[thread] && (this.gridIndex === 1 || this.gridIndex === 2)) {
        internalOverrideThreads[thread] = true;
        try {
          const sourceOut = Memory.alloc(Process.pointerSize);
          sourceOut.writePointer(ptr(0));
          const rcRead = ReadDenseGrid(this.self, this.gridIndex, sourceOut);
          const source = sourceOut.readPointer();
          item.readDenseGrid = rcRead;
          if (rcRead !== 0 && !source.isNull()) {
            this.output.writeU32(3);
            this.output.add(4).writeU32(17);
            this.output.add(8).writeU32(0x1cc98);
            this.output.add(12).writeU32(2);
            DenseGridToIntermediate(source, 0, this.gridIndex, this.output);
            returnValue.replace(1);
            item.applied = true;
          }
        } catch (error) {
          item.error = String(error);
        } finally {
          delete internalOverrideThreads[thread];
        }
      }
      this.validation.dense17.push(item);
    }
  });

  Interceptor.attach(symbols.dense10Builder, {
    onEnter(args) {
      this.validation = currentValidation();
      if (!this.validation) return;
      this.self = this.context.ecx;
      this.gridIndex = args[0].toUInt32();
      this.output = args[1];
    },
    onLeave(returnValue) {
      if (!this.validation) return;
      const item = { index: this.gridIndex, originalResult: returnValue.toUInt32(), applied: false };
      const thread = String(Process.getCurrentThreadId());
      if (observeOnly) {
        item.observed = true;
      } else if (this.validation.dense17.length === 0 && !denseDispatcherReady()) {
        item.error = 'DenseGridToIntermediate dispatcher not initialized';
      } else if (this.validation.dense17.length === 0 && !internalOverrideThreads[thread] &&
          (this.gridIndex === 1 || this.gridIndex === 2)) {
        internalOverrideThreads[thread] = true;
        try {
          const sourceOut = Memory.alloc(Process.pointerSize);
          sourceOut.writePointer(ptr(0));
          const rcRead = ReadDenseGrid(this.self, this.gridIndex, sourceOut);
          const source = sourceOut.readPointer();
          item.readDenseGrid = rcRead;
          if (rcRead !== 0 && !source.isNull()) {
            this.output.writeU32(3);
            this.output.add(4).writeU32(10);
            this.output.add(8).writeU32(0x5dc0);
            this.output.add(12).writeU32(1);
            DenseGridToIntermediate(source, 0, this.gridIndex, this.output);
            returnValue.replace(1);
            item.applied = true;
          }
        } catch (error) {
          item.error = String(error);
        } finally {
          delete internalOverrideThreads[thread];
        }
      }
      this.validation.dense10.push(item);
    }
  });

  Interceptor.attach(symbols.auxiliaryBuilder, {
    onEnter() {
      this.validation = currentValidation();
      if (!this.validation) return;
      this.self = this.context.ecx;
      this.compact = Memory.alloc(0x1000);
      this.compact.writeByteArray(new Uint8Array(0x1000));
      this.item = { converted: false, applied: false };
      // Observe-only mode performs 0-byte modification: do not even run Canon's
      // grid conversion, which would mutate EdsCFParse internal state.
      if (observeOnly) {
        this.item.observed = true;
      } else {
        try {
          this.item.convertResult = ConvertGrid33ForCamera(this.self);
          this.item.readCompactGrid = ReadCompactGrid(this.self, 1, this.compact);
          this.item.converted = this.item.convertResult !== 0 && this.item.readCompactGrid !== 0;
        } catch (error) {
          this.item.error = String(error);
        }
      }
      this.validation.auxiliary.push(this.item);
    },
    onLeave() {
      if (!this.validation || !this.item || !this.item.converted || this.item.error) return;
      // Observe-only mode performs 0-byte modification: never write 0x1f02.
      if (observeOnly) {
        this.item.observed = true;
        return;
      }
      try {
        this.item.setResult = SetInternalProperty(this.self, 0x1f02, 0x1000, this.compact, 0, 1);
        this.item.applied = this.item.setResult === 0;
      } catch (error) {
        this.item.error = String(error);
      }
    }
  });
}

function hookCompiler() {
  let module;
  try { module = Process.getModuleByName('EdsCFParse.dll'); } catch (_) { return false; }
  const createExport = ex(module, 'EdsCfpCreateRef');
  const setExport = ex(module, 'EdsCfpSetPropertyData');
  const sizeExport = ex(module, 'EdsCfpGetPropertySize');
  const getExport = ex(module, 'EdsCfpGetPropertyData');
  const releaseExport = ex(module, 'EdsCfpRelease');
  if (!createExport || !setExport || !sizeExport || !getExport || !releaseExport) return false;

  const resolved = resolveAcceptanceSymbols(module);
  const symbols = resolved.symbols;
  acceptanceVariants = resolved.variants;
  acceptanceVtableVerified = resolved.vtableVerified;
  installAcceptanceHooks(module, symbols);
  const GetPropertyData = new NativeFunction(
    getExport.address, 'uint32', ['pointer', 'uint32', 'uint32', 'uint32', 'pointer'], CFP_ABI
  );

  Interceptor.attach(createExport.address, {
    onEnter(args) {
      this.path = readNativePath(args[0]);
      this.outRef = args[3];
      this.isTarget = observeOnly || sameArmedPath(this.path);
    },
    onLeave(returnValue) {
      if (!this.isTarget || returnValue.toUInt32() !== 0 || !this.outRef || this.outRef.isNull()) return;
      try {
        const ref = this.outRef.readPointer();
        if (ref.isNull()) throw new Error('EdsCfpCreateRef returned a null reference');
        const key = pointerKey(ref);
        targetRefs[key] = { refKey: key, path: this.path, validation: null };
        emit({ type: 'target_pf3_opened', path: this.path, ref: key });
      } catch (error) {
        emit({ type: 'compiler_target_error', reason: String(error) });
      }
    }
  });

  Interceptor.attach(setExport.address, {
    onEnter(args) {
      const state = targetRefs[pointerKey(args[0])];
      if (!state) return;
      const property = args[1].toUInt32();
      const size = args[3].toUInt32();
      // Any target-ref input mutation invalidates evidence from an earlier
      // compiler output, including a previous camera ID or descriptor.
      lastValidatedCompile = null;
      lastValidatedOutput = null;
      try {
        if (property === 0x01000001 && size === 4) {
          capturedCameraId = readBytes(args[4], size);
          emit({ type: 'compiler_input_captured', input: 'cameraId', size: size, cameraIdHex: bytesToHex(capturedCameraId) });
        } else if (property === 0x01000210 && size > 0 && size <= 1048576) {
          capturedDescriptor = readBytes(args[4], size);
          emit({ type: 'compiler_input_captured', input: 'descriptor', size: size });
        }
      } catch (error) {
        emit({ type: 'compiler_input_error', property: property, size: size, error: String(error) });
      }
    }
  });

  Interceptor.attach(sizeExport.address, {
    onEnter(args) {
      this.ref = args[0];
      this.property = args[1].toUInt32();
      this.sizeOut = args[4];
      this.validation = this.property === 0x01000203 ? startCompilerCall(this.ref, 'size', 0) : null;
    },
    onLeave(returnValue) {
      if (!this.validation) return;
      try {
        if (returnValue.toUInt32() === 0 && this.sizeOut && !this.sizeOut.isNull()) {
          this.validation.outputSize = this.sizeOut.readU32();
        }
      } catch (error) {
        this.validation.errors.push(String(error));
      }
      endCompilerCall(this.validation);
    }
  });

  Interceptor.attach(getExport.address, {
    onEnter(args) {
      this.ref = args[0];
      this.property = args[1].toUInt32();
      this.requestedSize = args[3].toUInt32();
      this.output = args[4];
      this.validation = this.property === 0x01000203
        ? startCompilerCall(this.ref, 'data', this.requestedSize) : null;
      if (this.validation) emit({ type: 'target_pf3_compile_started', size: this.requestedSize });
    },
    onLeave(returnValue) {
      if (!this.validation) return;
      const originalRc = returnValue.toUInt32();
      // Observe-only mode performs 0-byte modification: never write full33 tables
      // into Canon's output buffer.
      if (!observeOnly && originalRc === 0 && this.requestedSize === 431616 && this.output && !this.output.isNull() &&
          this.validation.dense17.length === 0 && this.validation.dense10.length === 0) {
        this.validation.full33 = applyFull33Tables(GetPropertyData, this.ref, this.output);
      }
      const summary = summarizeValidation(this.validation);
      summary.originalRc = originalRc;
      lastCompilerValidation = summary;
      this.validation.completed = true;
      endCompilerCall(this.validation);
      // Observe-only mode performs 0-byte modification: never retain a validated
      // output and never alter Canon's return value. Report what the compiler did.
      if (observeOnly) {
        lastValidatedCompile = null;
        lastValidatedOutput = null;
        emit({ type: 'observe_compile_seen', size: this.requestedSize, compilerPath: summary.compilerPath, validation: summary });
        return;
      }
      if (originalRc === 0 && summary.ok) {
        try {
          lastValidatedOutput = readBytes(this.output, this.requestedSize);
          lastValidatedCompile = summary;
          emit({ type: 'compiler_validation_pass', validation: summary });
        } catch (error) {
          lastValidatedCompile = null;
          lastValidatedOutput = null;
          summary.ok = false;
          returnValue.replace(1);
          emit({
            type: 'compiler_validation_failed',
            reason: 'Could not retain the validated Canon compiler output: ' + String(error),
            validation: summary
          });
        }
      } else {
        lastValidatedCompile = null;
        lastValidatedOutput = null;
        summary.ok = false;
        if (originalRc === 0) returnValue.replace(1);
        emit({
          type: 'compiler_validation_failed',
          reason: originalRc === 0
            ? 'Canon-native PF3 acceptance did not complete every required table conversion'
            : 'Canon PF3 compiler returned error ' + originalRc,
          validation: summary
        });
      }
    }
  });

  Interceptor.attach(releaseExport.address, {
    onEnter(args) { this.key = pointerKey(args[0]); },
    onLeave() { if (targetRefs[this.key]) delete targetRefs[this.key]; }
  });

  compilerHooked = true;
  compilerHookFailed = false;
  emit({
    type: 'compiler_hooks_resolved',
    resolver: 'semantic-signatures-v2',
    moduleSize: module.size,
    variants: resolved.variants,
    vtableVerified: resolved.vtableVerified,
    addresses: Object.fromEntries(Object.entries(symbols).map(([name, address]) => [name, address.sub(module.base).toString()]))
  });
  return true;
}

function hookEdsdk() {
  let module;
  try { module = Process.getModuleByName('EDSDK.dll'); } catch (_) { return false; }
  const target = ex(module, 'EdsSetPropertyData');
  if (!target) return false;
  const abi = Process.arch === 'ia32' ? 'stdcall' : 'default';
  const argumentTypes = ['pointer', 'uint32', 'int32', 'uint32', 'pointer'];
  const OriginalEdsSetPropertyData = new NativeFunction(target.address, 'uint32', argumentTypes, abi);
  edsReplacement = new NativeCallback(function(cameraRef, property, inParam, size, data) {
    const prop = Number(property) >>> 0;
    const param = Number(inParam) | 0;
    const n = Number(size) >>> 0;
    const observedSlot = param - 32;
    const isUserDefSlot = observedSlot >= 1 && observedSlot <= 3;

    // Read-only observation mode performs 0-byte argument modification. It only
    // records the registration transaction. blockWritesInObserveOnly can reject
    // the 0x01000203 write entirely without ever forwarding a mutated buffer.
    if (observeOnly) {
      if (prop === 0x01000203) {
        emit({
          type: 'observe_registration_seen', slot: observedSlot, inParam: param,
          size: n, isUserDefSlot: isUserDefSlot, argumentsModified: false,
          payloadReplaced: false, willBlock: !!blockWritesInObserveOnly
        });
      } else if (prop === 0x00000115) {
        emit({ type: 'control115_seen', slot: observedSlot, size: n, untouched: true });
      }
      if (blockWritesInObserveOnly && prop === 0x01000203) {
        emit({ type: 'registration_blocked', reason: 'observe-only mode did not forward the camera write', size: n, slot: observedSlot, inParam: param, isUserDefSlot: isUserDefSlot, originalCalled: false });
        return 1;
      }
      return OriginalEdsSetPropertyData(cameraRef, prop, param, n, data);
    }

    // 0x00000115 is binary state/control data. Observe only; do not modify.
    if (prop === 0x00000115 && armed && isUserDefSlot) {
      emit({ type: 'control115_seen', slot: observedSlot, size: n, untouched: true });
    }
    // A registration to a slot outside User Def. 1..3 while armed must never
    // reach the camera unvalidated: block it before the original call.
    if (armed && prop === 0x01000203 && !isUserDefSlot) {
      emit({ type: 'registration_blocked', reason: 'outside-user-def-slot: armed 0x01000203 targeted a slot outside User Def. 1..3', size: n, slot: observedSlot, originalCalled: false });
      return 1;
    }
    if (!armed || prop !== 0x01000203 || !isUserDefSlot) {
      return OriginalEdsSetPropertyData(cameraRef, prop, param, n, data);
    }

    let nativeCarrier = null;
    let compilerValidated = false;
    try {
      if (n <= 0 || n > 1048576 || data.isNull()) throw new Error('Canon registration buffer is invalid');
      nativeCarrier = readBytes(data, n);
      compilerValidated = !!lastValidatedCompile &&
        lastValidatedCompile.outputSize === n && bytesEqual(lastValidatedOutput, nativeCarrier);
      emit({
        type: 'registration_seen', slot: observedSlot, inParam: param, size: n,
        armed: true, compilerValidated: compilerValidated,
        argumentsModified: false, payloadReplaced: false
      });
      emit({ type: 'compiler_transport_match', exact: compilerValidated, size: n, slot: observedSlot });
      if (!compilerValidated) {
        const reason = 'EOS Utility transport buffer did not exactly match a fully validated target-PF3 compiler output';
        emit({ type: 'registration_blocked', reason: reason, size: n, slot: observedSlot, originalCalled: false });
        return 1;
      }
      const family = detectCarrierFamily(n);
      emit({
        type: 'carrier_family_detected', familyId: family.id,
        familyStatus: family.known ? 'known-observation' : 'new-observation',
        compilerRoute: 'original-eos-utility-native-compiler', size: n,
        modelSpecificBuilder: false, validatedForWrite: true
      });
      emit({
        type: 'native_payload_observed', slot: observedSlot, inParam: param,
        size: n, readOnly: true, argumentsModified: false, payloadReplaced: false
      }, nativeCarrier.buffer);
    } catch (error) {
      const reason = 'Could not validate Canon original registration buffer: ' + String(error);
      emit({ type: 'registration_blocked', reason: reason, size: n, slot: observedSlot, originalCalled: false });
      return 1;
    }

    // The original Canon call is reached only after all target-PF3 checks pass.
    // Pointer, size, property and inParam are forwarded byte-for-byte unchanged.
    const rc = Number(OriginalEdsSetPropertyData(cameraRef, prop, param, n, data)) >>> 0;
    emit({
      type: 'registration_return', slot: observedSlot, rc: rc, size: n,
      patched: false, argumentsModified: false, payloadReplaced: false,
      compilerValidated: true
    });
    if (rc === 0) {
      armed = false;
      emit({
        type: 'install_success', slot: observedSlot, styleName: armedName,
        payloadWriteOK: true, control115Patched: false,
        payloadReplaced: false, originalCanonTransaction: true
      });
    } else {
      emit({ type: 'install_error', reason: 'Canon original registration write failed', rc: rc, slot: observedSlot });
    }
    return rc;
  }, 'uint32', argumentTypes, abi);
  Interceptor.replace(target.address, edsReplacement);
  edsHooked = true;
  return true;
}

function clearTargetState() {
  for (const key of Object.keys(targetRefs)) delete targetRefs[key];
  for (const key of Object.keys(activeCompilerCalls)) delete activeCompilerCalls[key];
  for (const key of Object.keys(internalOverrideThreads)) delete internalOverrideThreads[key];
  capturedCameraId = null;
  capturedDescriptor = null;
  lastValidatedCompile = null;
  lastValidatedOutput = null;
  lastCompilerValidation = null;
}

function armDynamic(slot, pf3Path, styleName) {
  const selectedSlot = parseInt(slot);
  if (selectedSlot < 0 || selectedSlot > 3) throw new Error('slot must be 0..3');
  const path = String(pf3Path || '');
  if (!path) throw new Error('PF3 path is required');
  if (observeOnly) throw new Error('Cannot arm while observe-only mode is enabled');
  if (!compilerHooked || !edsHooked) throw new Error('Canon compiler/transport hooks are not ready');
  clearTargetState();
  armedSlot = selectedSlot;
  armedPf3Path = path;
  armedName = String(styleName || 'PICTURE STYLE').substring(0, 31);
  armed = true;
  emit({
    type: 'armed', slot: selectedSlot || null,
    slotPolicy: 'dynamic-user-def-1-to-3', styleName: armedName,
    compilerPolicy: 'patch-only-the-selected-pf3-inside-edscfparse',
    transportPolicy: 'original-canon-buffer-observation-only'
  });
  return true;
}

function armCompilerForOfflineTest(pf3Path, styleName) {
  const path = String(pf3Path || '');
  if (!path) throw new Error('PF3 path is required');
  if (!compilerHooked) throw new Error('Canon compiler hooks are not ready');
  clearTargetState();
  armedSlot = 0;
  armedPf3Path = path;
  armedName = String(styleName || 'PICTURE STYLE').substring(0, 31);
  armed = true;
}

function scan() {
  let compiler = null;
  try { compiler = Process.getModuleByName('EdsCFParse.dll'); } catch (_) {}
  if (!compilerHooked && !compilerHookFailed) {
    try { hookCompiler(); }
    catch (error) {
      compilerHookFailed = true;
      emit({ type: 'hook_error', component: 'EdsCFParse', error: String(error) });
    }
  }
  // EDSDK.dll loads at EOS Utility startup, but EdsCFParse.dll is lazy-loaded
  // only when a PF3 is compiled, which always precedes any 0x01000203 camera
  // transport. Installing the EdsSetPropertyData replacement only after the
  // compiler signatures resolve removes the race where the transport hook is
  // live while the compiler state is indeterminate, and guarantees a
  // fail-closed signature resolution leaves EOS Utility's EdsSetPropertyData
  // entirely untouched.
  if ((compilerHooked || observeOnly) && !edsHooked) {
    try { hookEdsdk(); }
    catch (error) { emit({ type: 'hook_error', component: 'EDSDK', error: String(error) }); }
  }
  if (compiler && compilerHooked && edsHooked && !readySent) {
    readySent = true;
    emit({
      type: 'ready', cfpPath: compiler.path, cfpSize: compiler.size,
      compilerRoute: 'in-place-canon-native-pf3-acceptance',
      transportMutation: false, modelSpecificBuilder: false
    });
  }
}

scan();
setInterval(scan, 250);

rpc.exports = {
  compile: function(path, cameraIdHex, descriptorHex) {
    return compilePf3(path, cameraIdHex, descriptorHex);
  },
  detectfamilysize: function(size) {
    return detectCarrierFamily(Number(size));
  },
  testnativecompile: function(pf3Path, styleName, cameraIdHex, descriptorHex) {
    armCompilerForOfflineTest(pf3Path, styleName);
    return compilePf3(pf3Path, cameraIdHex, descriptorHex);
  },
  // Backwards-compatible offline research entry points. They exercise the
  // in-place Canon compiler path; nativeHex is used only for a size assertion.
  testcarrierfamily: function(pf3Path, nativeHex, styleName, cameraIdHex, descriptorHex) {
    const nativeCarrier = hexToBytes(nativeHex);
    armCompilerForOfflineTest(pf3Path, styleName);
    const compiled = compilePf3(pf3Path, cameraIdHex, descriptorHex);
    compiled[0].observedCarrierSize = nativeCarrier.length;
    compiled[0].carrierSizeMatches = compiled[1].byteLength === nativeCarrier.length;
    return compiled;
  },
  testmodern83076: function(pf3Path, nativeHex, styleName, cameraIdHex, descriptorHex) {
    const nativeCarrier = hexToBytes(nativeHex);
    if (nativeCarrier.length !== 83076) throw new Error('testmodern83076 requires an 83076-byte carrier');
    armCompilerForOfflineTest(pf3Path, styleName);
    return compilePf3(pf3Path, cameraIdHex, descriptorHex);
  },
  armdynamic: function(slot, pf3Path, styleName) {
    return armDynamic(slot, pf3Path, styleName);
  },
  disarm: function() {
    armed = false;
    armedSlot = 0;
    armedPf3Path = '';
    armedName = 'PICTURE STYLE';
    clearTargetState();
    return true;
  },
  setobserveonly: function(enabled, blockWrites) {
    observeOnly = !!enabled;
    if (typeof blockWrites !== 'undefined') blockWritesInObserveOnly = !!blockWrites;
    if (observeOnly) {
      // Observe-only and the armed write workflow are mutually exclusive.
      armed = false;
      armedSlot = 0;
      armedPf3Path = '';
      clearTargetState();
    }
    emit({ type: 'observe_only_set', observeOnly: observeOnly, blockWritesInObserveOnly: blockWritesInObserveOnly });
    if (observeOnly) scan();
    return { observeOnly: observeOnly, blockWritesInObserveOnly: blockWritesInObserveOnly };
  },
  status: function() {
    return {
      ready: readySent, armed: armed, slot: armedSlot, styleName: armedName,
      targetRefs: Object.keys(targetRefs).length,
      cameraIdCaptured: capturedCameraId !== null,
      descriptorCaptured: capturedDescriptor !== null,
      compilerValidated: lastValidatedCompile !== null,
      transportMutation: false,
      observeOnly: observeOnly,
      blockWritesInObserveOnly: blockWritesInObserveOnly,
      resolver: 'semantic-signatures-v2',
      variants: acceptanceVariants,
      vtableVerified: acceptanceVtableVerified
    };
  }
};
