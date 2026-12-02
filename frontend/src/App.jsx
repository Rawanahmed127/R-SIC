import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

/* 1. DEFAULT CONFIGURATION */
const DEFAULT_SOURCE = `. Sum a table - edit me, results update live
SUM     START   1000
FIRST   LDX     ZERO
        LDA     ZERO
LOOP    ADD     TABLE,X
        TIX     COUNT
        JLT     LOOP
        COMP    LIMIT
        STA     TOTAL
        RSUB
ZERO    WORD    0
COUNT   WORD    5
LIMIT   WORD    100
TABLE   RESW    5
TOTAL   RESW    1
        END     FIRST
`;

// Available result tabs in the application.
const TABS = [
  "Listing",
  "SYMTAB",
  "Object code",
  "HTE",
  "Pass 1",
  "Pass 2",
  "Diagnostics",
  "Simulator",
  "Test suite",
];

// Approximate editor line height (used for error navigation).
const LINE_H = 21;

/*2. API COMMUNICATION */
// Sends requests to the Python backend and returns JSON responses.
async function api(path, body) {
  const res = await fetch(
    path,
    body
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify(body),
        }
      : undefined
  );

  // Handle unsuccessful HTTP responses.
  if (!res.ok) {
    throw new Error(
      (await res.json().catch(() => ({}))).error ||
      `HTTP ${res.status}`
    );
  }

  return res.json();
}

// Opens the browser's native save dialog to save a file.
async function saveAs(name, text, ext = ".asm") {
  if (!window.showSaveFilePicker) {
    throw new Error(
      "Save location selection is not supported in this browser. Use Chrome or Edge."
    );
  }

  try {

  // Ask the user to choose the destination and filename.
    const handle = await window.showSaveFilePicker({
      suggestedName: name,
      types: [
        {
          description: "SIC assembly source",
          accept: {
            "text/plain": [ext],
          },
        },
      ],
    });

    // Write the generated content to the selected file.
    const w = await handle.createWritable();

    await w.write(text);
    await w.close();

  } catch (e) {
    // Ignore cancellation by the user.
    if (e.name === "AbortError") return;

    throw e;
  }
}

async function copyText(text) {
  let clipboardError;
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (error) {
      clipboardError = error;
    }
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);

  try {
    textarea.select();
    if (!document.execCommand("copy")) {
      throw clipboardError || new Error("The browser denied clipboard access.");
    }
  } finally {
    textarea.remove();
  }
}

/*3. CODE EDITOR COMPONENT */
// Displays the SIC source code with a line-number gutter.
// Error lines are highlighted using the errorLines property.
function Editor({ source, setSource, errorLines, taRef }) {
  const gutter = useRef(null);

  // Calculate the total number of lines in the source code.
  const lines = source.split("\n").length;

  return (
    <div className="editor">

      {/* Line-number gutter */}
      <div className="gutter" aria-hidden="true">
        <div ref={gutter}>
          {Array.from({ length: lines }, (_, i) => (
            <div
              key={i}
              className={errorLines.has(i + 1) ? "gl err" : "gl"}
            >
              {i + 1}
            </div>
          ))}
        </div>
      </div>

      {/* Main source-code input */}
      <textarea
        ref={taRef}
        value={source}
        spellCheck={false}
        wrap="off"
        aria-label="SIC assembly source"
        onChange={(e) => setSource(e.target.value)}

        // Keep line numbers synchronized with editor scrolling.
        onScroll={(e) => {
          gutter.current.style.transform =
            `translateY(${-e.target.scrollTop}px)`;
        }}
      />
    </div>
  );
}

/*  4. ASSEMBLY RESULT COMPONENTS */
// Displays the complete assembly listing:
// source line, location counter, object code, and source statement.
function Listing({ r }) {
  return (
    <table className="grid listing">
      <thead>
        <tr>
          <th>Line</th>
          <th>LOC</th>
          <th>Object code</th>
          <th>Source</th>
        </tr>
      </thead>

      <tbody>
        {r.statements.map((s) => (
          <tr
            key={s.line}
            className={`${s.kind} ${s.valid ? "" : "bad"}`}
          >
            <td className="dim">{s.line}</td>

            <td className="addr">{s.loc}</td>

            <td
              className={s.object ? "obj" : "dim"}
              title={s.object ? "" : s.note}
            >
              {s.kind === "stmt"
                ? s.object || "no object"
                : ""}
            </td>

            <td className="src">
              {s.source || " "}

              {s.kind === "stmt" && !s.object && s.valid && (
                <em> {s.note}</em>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// Displays the Symbol Table generated during Pass 1.
// Each symbol is associated with its address and source line.
function SymTab({ r }) {
  if (!r.symtab.length) {
    return <Empty text="No symbols defined yet." />;
  }

  return (
    <table className="grid narrow">
      <thead>
        <tr>
          <th>Symbol</th>
          <th>Address</th>
          <th>Defined on line</th>
        </tr>
      </thead>

      <tbody>
        {r.symtab.map((s) => (
          <tr key={s.symbol}>
            <td className="sym">{s.symbol}</td>
            <td className="addr">{s.address}</td>
            <td className="dim">{s.line}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}


// Displays generated machine instructions and their object codes.
function ObjectCode({ r }) {
  // Select statements that have valid location addresses.
  const rows = r.statements.filter(
    (s) => s.kind === "stmt" && s.loc
  );

  return (
    <table className="grid">
      <thead>
        <tr>
          <th>LOC</th>
          <th>Object code</th>
          <th>Statement</th>
          <th>Why</th>
        </tr>
      </thead>

      <tbody>
        {rows.map((s) => (
          <tr key={s.line}>
            <td className="addr">{s.loc}</td>

            <td className={s.object ? "obj" : "dim"}>
              {s.object || "none"}
            </td>

            <td className="src">
              {s.label.padEnd(7)}
              {s.op.padEnd(6)}
              {s.operand}
            </td>

            <td className="dim">
              {s.object
                ? `${s.object.length / 2} byte${s.object.length > 2 ? "s" : ""}`
                : s.note}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/*5. MEMORY MAP */

// Visually represents the memory occupied by Text records.
// Reserved storage locations appear as gaps between blocks.
function MemoryMap({ records }) {

  // Extract memory addresses and lengths from Text records.
  const t = records
    .filter((x) => x.startsWith("T"))
    .map((x) => {
      const p = x.split("^");

      return {
        start: parseInt(p[1], 16),
        len: parseInt(p[2], 16),
      };
    });

  if (!t.length) return null;

  // Determine the memory range.
  const lo = Math.min(...t.map((x) => x.start));
  const hi = Math.max(...t.map((x) => x.start + x.len));
  const span = hi - lo;

  return (
    <figure className="memmap">
      <figcaption>
        Memory map: each block is one Text record;
        hatched space is a reserved-storage gap.
      </figcaption>

      <div className="bar">
        {t.map((x, i) => (
          <div
            key={i}
            className="seg"
            style={{
              left: `${((x.start - lo) / span) * 100}%`,
              width: `${(x.len / span) * 100}%`,
            }}
            title={`T${i + 1}: ${x.start
              .toString(16)
              .toUpperCase()
              .padStart(4, "0")}, ${x.len} bytes`}
          >
            <span>{x.len}</span>
          </div>
        ))}
      </div>

      {/* Display the beginning and ending addresses. */}
      <div className="ends">
        <span>
          {lo.toString(16).toUpperCase().padStart(4, "0")}
        </span>

        <span>
          {hi.toString(16).toUpperCase().padStart(4, "0")}
        </span>
      </div>
    </figure>
  );
}

/* 6. HTE RECORDS */

// Displays the generated Header, Text, and End records.
// Also provides a button to copy the complete HTE output.
function Hte({ r }) {
  const [copyStatus, setCopyStatus] = useState("");

  useEffect(() => {
    setCopyStatus("");
  }, [r.hte]);

  const onCopy = async () => {
    try {
      await copyText(r.hte.join("\n"));
      setCopyStatus("HTE copied to clipboard.");
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setCopyStatus(`Could not copy HTE: ${message}`);
    }
  };

  if (!r.hte.length) {
    return (
      <Empty text="HTE records are produced only when the program assembles without errors." />
    );
  }

  return (
    <div>

      {/* Visual memory representation */}
      <MemoryMap records={r.hte} />

      {/* Display individual H, T, and E records */}
      <div className="hte">
        {r.hte.map((rec, i) => {
          const p = rec.split("^");

          return (
            <div key={i} className="rec">
              <b className={`k${p[0]}`}>{p[0]}</b>

              {p.slice(1).map((f, j) => (
                <span
                  key={j}
                  className={
                    p[0] === "T" && j > 2
                      ? "obj"
                      : "field"
                  }
                >
                  {f}
                </span>
              ))}

              {p[0] === "T" && (
                <small>
                  {parseInt(p[2], 16)} / 30 bytes
                </small>
              )}
            </div>
          );
        })}
      </div>

      {/* Copy all HTE records */}
      <button className="ghost" onClick={onCopy}>
        Copy HTE
      </button>
      {copyStatus && (
        <span
          className={
            `copy-status ${copyStatus.startsWith("Could not") ? "error" : ""}`
          }
          role={copyStatus.startsWith("Could not") ? "alert" : "status"}
        >
          {copyStatus}
        </span>
      )}
    </div>
  );
}


/* 7. PASS 1 AND PASS 2 TRACES */
// Displays the internal execution trace of either assembly pass.
// Pass 1 focuses on LOCCTR and symbol processing.
// Pass 2 focuses on instruction encoding and object generation.
function PassTrace({ rows, pass }) {
  return (
    <table className="grid">
      <thead>
        <tr>
          <th>Line</th>
          <th>LOC</th>
          <th>Statement</th>

          <th>
            {pass === 1 ? "Action" : "Encoding"}
          </th>

          <th>
            {pass === 1 ? "LOCCTR after" : "Object"}
          </th>
        </tr>
      </thead>

      <tbody>
        {rows.map((t, i) => (
          <tr key={i}>
            <td className="dim">{t.line}</td>

            <td className="addr">{t.loc}</td>

            <td className="src">{t.text}</td>

            <td>
              {pass === 1 ? t.action : t.detail}
            </td>

            <td className={pass === 1 ? "addr" : "obj"}>
              {pass === 1 ? t.locctr : t.object}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/* 8. DIAGNOSTICS */
// Displays assembly errors and warnings.
// Clicking an error navigates directly to its source-code line.
function Diagnostics({ r, jump }) {
  if (!r.diagnostics.length) {
    return (
      <Empty
        text="No errors or warnings. The program assembled cleanly."
        ok
      />
    );
  }

  return (
    <ul className="diags">
      {r.diagnostics.map((d, i) => (
        <li key={i} className={d.severity}>
          <div className="diag-heading">
            <code>
              {d.severity.toUpperCase()}: {d.code}
            </code>
            <span>
              Line:{" "}
              <button
                aria-label={`Go to line ${d.line}`}
                onClick={() => jump(d.line)}
              >
                {d.line}
              </button>
            </span>
            <span>Pass: {d.pass}</span>
          </div>

          <p>
            <strong>Description:</strong> {d.message}
          </p>

          {d.suggestion && (
            <p className="suggestion">
              <strong>Suggested Fix:</strong> {d.suggestion}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

// Reusable message component for empty states and success messages.
function Empty({ text, ok }) {
  return (
    <p className={ok ? "empty ok" : "empty"}>
      {text}
    </p>
  );
}


/* 9. SIC / SIC-XE SIMULATOR*/
// Interactive simulator for executing assembled SIC and SIC/XE programs.
// Supports step-by-step execution, register inspection, memory updates and,
// in SIC/XE mode, device output (WD fills the Output console).
const XE_REGS = ["A", "X", "L", "B", "S", "T", "F", "PC", "SW"];
const SIC_REGS = ["A", "X", "L", "PC", "SW"];

function Simulator({ source, ready, mode }) {
  const [sim, setSim] = useState(null);
  const [err, setErr] = useState("");
  const [k, setK] = useState(0);
  const [playing, setPlaying] = useState(false);
  const xe = mode === "xe";

  // Request program simulation from the Python backend.
  const run = async () => {
    setErr("");
    setPlaying(false);

    try {
      const s = await api(
        "/api/simulate",
        xe ? { source, mode: "xe" } : { source }
      );

      if (!s.ok) {
        setErr(s.error);
        setSim(null);
        return;
      }

      setSim(s);
      setK(0);

    } catch (e) {
      setErr(e.message);
    }
  };


  // Automatically advance execution while Play is active.
  useEffect(() => {
    if (!playing || !sim) return undefined;

    // Stop playback when the last instruction is reached.
    if (k >= sim.steps.length) {
      setPlaying(false);
      return undefined;
    }

    const id = setTimeout(() => {
      setK((v) => v + 1);
    }, 350);

    return () => clearTimeout(id);
  }, [playing, sim, k]);

  // Reconstruct memory based on the currently selected execution step.
  const mem = useMemo(() => {
    if (!sim) return null;

// Convert the initial memory from hexadecimal to bytes.
    const bytes = sim.initial_memory
      .match(/../g)
      .map((h) => parseInt(h, 16));

    const base = parseInt(sim.start, 16);

// Apply all memory writes that occurred before the current step.
    for (let i = 0; i < k; i++) {
      for (const w of sim.steps[i].writes) {
        (w.hex.match(/../g) || []).forEach((h, j) => {
          const at = parseInt(w.addr, 16) - base + j;
          // Ignore writes outside the displayed memory window.
          if (at >= 0 && at < bytes.length) bytes[at] = parseInt(h, 16);
        });
      }
    }

// Highlight memory locations modified by the latest instruction.
    const hot = new Set();

    if (k > 0) {
      for (const w of sim.steps[k - 1].writes) {
        for (let j = 0; j < w.hex.length / 2; j++) {
          hot.add(parseInt(w.addr, 16) + j);
        }
      }
    }

    return { bytes, base, hot };
  }, [sim, k]);

  // Device output produced up to the current step (SIC/XE: WD instructions).
  const consoleText = useMemo(() => {
    if (!sim || !xe) return "";
    let out = "";
    for (let i = 0; i < k; i++) {
      for (const e of sim.steps[i].io || []) {
        if (e.dir === "out") out += String.fromCharCode(e.byte);
      }
    }
    return out;
  }, [sim, k, xe]);


// Simulation is available only after successful assembly.
  if (!ready) {
    return (
      <Empty text="Assemble the program without errors to run it." />
    );
  }

// Determine the register values at the current step.
  const regs = sim
    ? k === 0
      ? sim.initial_regs
      : sim.steps[k - 1].regs
    : null;

// Get information about the most recently executed instruction.
  const cur = sim && k > 0
    ? sim.steps[k - 1]
    : null;

// Generate memory table row addresses.
  const rows = [];

  if (mem) {
    for (
      let a = mem.base - (mem.base % 16);
      a < mem.base + mem.bytes.length;
      a += 16
    ) {
      rows.push(a);
    }
  }


  return (
    <div className="sim">

      {/* Simulation controls */}
      <div className="simbar">
        <button className="primary" onClick={run}>
          {sim ? "Reload program" : "Load and run"}
        </button>

        {sim && (
          <>
            <button
              className="ghost"
              onClick={() => setK(0)}
            >
              Reset
            </button>

            <button
              className="ghost"
              disabled={k === 0}
              onClick={() => setK(k - 1)}
            >
              Back
            </button>

            <button
              className="ghost"
              disabled={k >= sim.steps.length}
              onClick={() => setK(k + 1)}
            >
              Step
            </button>

            <button
              className="ghost"
              disabled={k >= sim.steps.length}
              onClick={() => setPlaying(!playing)}
            >
              {playing ? "Pause" : "Play"}
            </button>

            {/* Execution progress slider */}
            <input
              type="range"
              min="0"
              max={sim.steps.length}
              value={k}
              onChange={(e) => setK(+e.target.value)}
              aria-label="Execution step"
            />

            <span className="dim">
              step {k} / {sim.steps.length}
            </span>
          </>
        )}
      </div>


      {/* Display simulation errors */}
      {err && <p className="empty">{err}</p>}


      {sim && (
        <>

          {/* CPU register values */}
          <div className={`regs ${xe ? "xe" : ""}`}>
            {(xe ? XE_REGS : SIC_REGS).map((n) => (
              <div key={n} className={n === "F" ? "freg" : ""}>
                <small>{n === "F" && regs.Fd !== undefined ? `F = ${regs.Fd}` : n}</small>
                <b>{regs[n]}</b>
              </div>
            ))}

            <div className="wide">
              <small>Executing</small>

              <b>
                {cur
                  ? `${cur.pc}  ${cur.text}`
                  : "not started"}
              </b>
            </div>
          </div>


          {/* Display the final execution state */}
          {k === sim.steps.length && (
            <p className="halt">{sim.halt}</p>
          )}


          <div className="simcols">

            {/* Memory table */}
            <table className="grid mem">
              <thead>
                <tr>
                  <th></th>

                  {Array.from({ length: 16 }, (_, i) => (
                    <th key={i}>
                      {i.toString(16).toUpperCase()}
                    </th>
                  ))}
                </tr>
              </thead>

              <tbody>
                {rows.map((a) => (
                  <tr key={a}>
                    <td className="addr">
                      {a.toString(16).toUpperCase().padStart(4, "0")}
                    </td>

                    {Array.from({ length: 16 }, (_, i) => {
                      const ad = a + i;
                      const v = mem.bytes[ad - mem.base];

// Highlight the instruction currently being executed.
                      const isPc =
                        cur &&
                        ad >= parseInt(cur.pc, 16) &&
                        ad < parseInt(cur.pc, 16) + (cur.len || 3);

                      return (
                        <td
                          key={i}
                          className={`
                            ${mem.hot.has(ad) ? "hot" : ""}
                            ${isPc ? "pc" : ""}
                            ${v === undefined ? "none" : ""}
                          `}
                        >
                          {v === undefined
                            ? ""
                            : v.toString(16).toUpperCase().padStart(2, "0")}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>

            {/* Instruction execution history (a window of 200 steps around the current one) */}
            <ol className="steps">
              {sim.steps
                .map((s, i) => [s, i])
                .slice(
                  Math.max(0, Math.min(k - 100, sim.steps.length - 200)),
                  Math.max(0, Math.min(k - 100, sim.steps.length - 200)) + 200
                )
                .map(([s, i]) => (
                  <li
                    key={i}
                    className={i === k - 1 ? "on" : ""}
                  >
                    <button onClick={() => setK(i + 1)}>
                      <code>{s.pc}</code> {s.text}
                    </button>
                  </li>
                ))}
            </ol>
          </div>

          {/* Device output (SIC/XE) */}
          {xe && (
            <div className="console">
              <small>Output (device 05 and others, as written by WD)</small>
              <pre>{consoleText || " "}</pre>
            </div>
          )}
        </>
      )}
    </div>
  );
}


/* 10. AUTOMATED TEST SUITE */
// Performs additional consistency checks on the assembly results.
// These checks validate HTE records, symbols, and object-code lengths.
function selfChecks(r) {
  const out = [];

  // Helper function for adding individual test results.
  const add = (name, ok, detail = "") => {
    out.push({ name, ok, detail });
  };

  // First check whether assembly completed successfully.
  add(
    "Assembles without errors",
    r.success,
    r.success
      ? ""
      : `${r.stats.errors} error(s) - see the Diagnostics tab`
  );

  // Skip the remaining checks if assembly failed.
  if (!r.success) return out;

  const start = parseInt(r.program.start, 16);
  const end = parseInt(r.program.end, 16);
  const len = parseInt(r.program.length, 16);

  // Extract Text records from the generated HTE output.
  const T = r.hte
    .filter((x) => x.startsWith("T"))
    .map((x) => x.split("^"));

  const H = r.hte[0].split("^");
  const E = r.hte[r.hte.length - 1].split("^");


  // Check 1: Header length must match the program length.
  add(
    "Header length matches final LOCCTR - start",
    parseInt(H[3], 16) === len && end - start === len,
    `length ${len.toString(16).toUpperCase()}`
  );

  // Check 2: All defined symbols must be inside the program.
  add(
    "Symbols are inside the program",
    r.symtab.every((s) => {
      if (s.type === "A") return true; // absolute EQU value (SIC/XE), not an address
      const a = parseInt(s.address, 16);
      return a >= start && a <= end;
    })
  );


  // Check 3: Each Text record must contain at most 30 bytes.
  add(
    "Every Text record is at most 30 bytes",
    T.every((p) => parseInt(p[2], 16) <= 30),
    `${T.length} Text record(s)`
  );


  // Check 4: Text record byte counts must match their data.
  add(
    "Text byte counts match their data",
    T.every(
      (p) =>
        p.slice(3).join("").length / 2 === parseInt(p[2], 16)
    )
  );


  // Check 5: Total Text record bytes must match object-code bytes.
  add(
    "Text bytes equal total object-code bytes",
    T.reduce((n, p) => n + parseInt(p[2], 16), 0) ===
      r.stats.object_bytes,
    `${r.stats.object_bytes} bytes`
  );


  // Check 6: Execution address must be inside the program.
  const ent = parseInt(E[1], 16);

  add(
    "Execution address is inside the program",
    (ent >= start && ent < end) || len === 0,
    E[1]
  );

  return out;
}


// Displays both current-program checks and fixed regression tests.
function TestSuite({ result }) {
  const [tests, setTests] = useState(null);
  const [err, setErr] = useState("");

  // Retrieve the backend's reference regression tests.
  const load = () => {
    setErr("");
    setTests(null);

    api("/api/tests")
      .then(setTests)
      .catch((e) => setErr(e.message));
  };

  // Load reference tests when the component mounts.
  useEffect(load, []);

  // Run validation checks on the current editor program.
  const checks = result ? selfChecks(result) : [];

  const passed = checks.filter((c) => c.ok).length;

  const errors = result
    ? result.diagnostics.filter((d) => d.severity === "error")
    : [];


  return (
    <div>

      {/* Current editor program tests */}
      <h3 className="h">
        Current editor program checks
      </h3>


      {!result ? (
        <Empty text="Assemble a program first." />
      ) : (
        <>
          <p className="suite">
            <b>{passed}/{checks.length}</b> checks pass for{" "}
            <b>{result.program.name}</b>{" "}

            <small className="dim">
              (updates every time you assemble)
            </small>
          </p>

          {/* Display individual check results */}
          <ul className="checks">
            {checks.map((c, i) => (
              <li key={i}>
                <span className={`pill ${c.ok ? "PASS" : "FAIL"}`}>
                  {c.ok ? "PASS" : "FAIL"}
                </span>

                {" "}{c.name}{" "}

                {c.detail && <small>{c.detail}</small>}
              </li>
            ))}
          </ul>


          {/* Display assembly errors */}
          {errors.length > 0 && (
            <ul className="diags">
              {errors.map((d, i) => (
                <li key={i} className="error">
                  <span>line {d.line}</span>
                  <code>{d.code}</code>
                  <span>{d.message}</span>
                  <small>pass {d.pass}</small>
                </li>
              ))}
            </ul>
          )}
        </>
      )}


      {/* Fixed reference regression tests */}
      <details className="ref">
        <summary>
          Project reference regression tests
          (fixed programs, separate from the editor)
        </summary>

        {err ? (
          <Empty text={err} />
        ) : !tests ? (
          <Empty text="Running tests..." />
        ) : (
          <>
            <p className="suite">
              <b>
                {tests.filter((t) => t.status === "PASS").length}/{tests.length}
              </b>{" "}
              reference tests pass{" "}

              <button
                className="ghost small"
                onClick={load}
              >
                Run reference tests again
              </button>
            </p>

            {tests.map((t) => (
              <details key={`${t.kind}-${t.name}`}>
                <summary>
                  <span className={`pill ${t.status}`}>
                    {t.status}
                  </span>

                  {" "}{t.name}{" "}

                  <small>{t.kind}</small>
                </summary>

                {/* Compare expected and actual results */}
                <div className="cmp">
                  <div>
                    <h4>Expected (hand-calculated)</h4>
                    <pre>{t.expected}</pre>
                  </div>

                  <div>
                    <h4>Actual</h4>
                    <pre>{t.actual}</pre>
                  </div>
                </div>

                {/* Display differences between results */}
                {t.diffs.map((d, i) => (
                  <p key={i} className="empty">
                    {d}
                  </p>
                ))}
              </details>
            ))}
          </>
        )}
      </details>
    </div>
  );
}


/* 11. MAIN APPLICATION */
// Main React component.
// Manages the editor, assembly process, results, themes, and navigation.
export default function App() {

  /* Application State  */

  const [source, setSource] = useState(DEFAULT_SOURCE);
  const [result, setResult] = useState(null);
  const [tab, setTab] = useState("Listing");

  // Restore the previously selected theme from local storage.
  const [theme, setTheme] = useState(
    () => localStorage.getItem("sic-theme") || "dark"
  );

  const [live, setLive] = useState(true);

  // Assembler mode: "sic" (standard SIC, project scope) or "xe" (SIC/XE extension).
  const [mode, setMode] = useState(() =>
    localStorage.getItem("sic-mode") === "xe" ? "xe" : "sic"
  );
  const modeRef = useRef(mode);
  const [online, setOnline] = useState(null);
  const [busy, setBusy] = useState(false);
  const [samples, setSamples] = useState([]);
  const [error, setError] = useState("");


  /*  References  */

  const taRef = useRef(null);
  const fileRef = useRef(null);
  const testSuiteRef = useRef(null);

  // Store the latest source to prevent outdated API responses.
  const sourceRef = useRef(source);

  // Track assembly requests to ignore outdated responses.
  const assembleRequestRef = useRef(0);


  /* Source Management*/
  // Update both React state and the source reference.
  const updateSource = (nextSource) => {
    sourceRef.current = nextSource;
    setSource(nextSource);
  };

  /*  Theme Management */
  // Apply the selected theme to the entire document.
  // Also save the preference for future visits.
  useEffect(() => {
    document.documentElement.dataset.theme = theme;

    localStorage.setItem("sic-theme", theme);
  }, [theme]);

  // Remember the selected mode and keep the ref used by in-flight requests current.
  useEffect(() => {
    modeRef.current = mode;
    localStorage.setItem("sic-mode", mode);
  }, [mode]);

  /*  Sample Loading  */
  // Retrieve available SIC sample programs from Python.
  useEffect(() => {
    api("/api/samples")
      .then(setSamples)
      .catch(() => {});
  }, []);

  /*  Assembly Process  */
  // Send the current source code to the assembler backend.
  const assemble = useCallback(async () => {
    const requestId = ++assembleRequestRef.current;
    const requestedSource = source;
    const requestedMode = mode;

    // An empty (or comment-only) editor is not a program: skip assembling so no
    // "missing END" error is reported for it.
    const hasCode = requestedSource
      .split("\n")
      .some((l) => l.trim() && !l.trim().startsWith("."));
    if (!hasCode) {
      setResult(null);
      setError("");
      setBusy(false);
      return;
    }

    setBusy(true);
    setResult(null);

    try {
      const data = await api("/api/assemble", {
        source: requestedSource,
        mode: requestedMode,
      });

      // Accept the response only if it belongs to the latest request.
      if (
        requestId === assembleRequestRef.current &&
        requestedSource === sourceRef.current &&
        requestedMode === modeRef.current
      ) {
        setResult({
          source: requestedSource,
          mode: requestedMode,
          data,
        });

        setOnline(true);
        setError("");
      }

    } catch (e) {

      // Display backend connection errors.
      if (
        requestId === assembleRequestRef.current &&
        requestedSource === sourceRef.current &&
        requestedMode === modeRef.current
      ) {
        setOnline(false);

        setError(
          `Cannot reach the backend (${e.message}). Start it with: python backend/app.py`
        );
      }

    } finally {

      // Reset the loading state for the latest request.
      if (requestId === assembleRequestRef.current) {
        setBusy(false);
      }
    }
  }, [source, mode]);

  /*  Test Runner */
  // Open the Test Suite tab, assemble the current program,
  // and scroll to the test section.
  const runCurrentTests = () => {
    setTab("Test suite");

    assemble();

    requestAnimationFrame(() => {
      testSuiteRef.current?.scrollIntoView({
        block: "start",
      });
    });
  };

  /* Live Assembly  */
  // Automatically assemble the source after the user stops typing.
  // The 450 ms delay prevents unnecessary requests while typing.
  useEffect(() => {
    if (!live) return undefined;

    const id = setTimeout(assemble, 450);

    return () => clearTimeout(id);
  }, [source, live, assemble]);

  /*  Keyboard Shortcuts  */
  // Ctrl + Enter assembles the program.
  useEffect(() => {
    const onKey = (e) => {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key === "Enter"
      ) {
        e.preventDefault();
        assemble();
      }
    };

    window.addEventListener("keydown", onKey);

    // Remove the event listener when the component unmounts.
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [assemble]);

  /*  Current Result Data  */
  // Use results only when they belong to the current source code.
  const currentResult =
    result?.source === source && result?.mode === mode ? result.data : null;
  // Collect all source lines that contain assembly errors.
  const errorLines = useMemo(
    () =>
      new Set(
        (currentResult?.diagnostics || [])
          .filter((d) => d.severity === "error")
          .map((d) => d.line)
      ),
    [currentResult]
  );


  /* Error Navigation */
  // Move the editor cursor to the source line containing an error.
  const jump = (line) => {
    const ta = taRef.current;

    const pos =
      source
        .split("\n")
        .slice(0, line - 1)
        .join("\n").length +
      (line > 1 ? 1 : 0);

    ta.focus();

    // Select the complete source line.
    ta.setSelectionRange(
      pos,
      pos + (source.split("\n")[line - 1] || "").length
    );

    // Scroll to the selected line.
    ta.scrollTop = Math.max(0, (line - 3) * LINE_H);
  };


  /*  File Loading */
  // Read an uploaded .asm, .txt, or .sic file.
  const onFile = async (e) => {
    const f = e.target.files[0];
    if (f) {
      updateSource(await f.text());
    }
    // Allow the same file to be selected again.
    e.target.value = "";
  };

  /*  File Saving */
  // Save source code or generated output files.
  const saveFile = async (name, text, ext) => {
    setError("");

    try {
      await saveAs(name, text, ext);

    } catch (e) {
      setError(`Could not save the file: ${e.message}`);
    }
  };


  /*  Exporting Results  */
  // Export the generated SYMTAB, Listing, Object Code,
  // Diagnostics, and HTE records into one text file.
  const exportAll = () => {
    if (!currentResult) return;

    const name = (
      currentResult.program.name.trim() || "program"
    ).replace(/\W+/g, "_");


    // Format the Symbol Table.
    const sym =
      currentResult.symtab
        .map((x) => `${x.symbol.padEnd(7)}${x.address}`)
        .join("\n") || "(none)";


    // Format the assembly listing.
    const listing = currentResult.statements
      .map((x) =>
        `${String(x.line).padStart(4)}  ${x.loc.padEnd(4)}  ${
          (x.kind === "stmt" ? x.object || "--" : "").padEnd(12)
        }  ${x.source}`
      )
      .join("\n");


    // Format the generated object code.
    const objs = currentResult.statements
      .filter((x) => x.kind === "stmt" && x.loc)
      .map((x) =>
        `${x.loc}  ${(x.object || "(none)").padEnd(12)}  ${
          x.label.padEnd(7)
        }${x.op.padEnd(6)}${x.operand}`
      )
      .join("\n");


    // Format assembly diagnostics.
    const diag =
      currentResult.diagnostics
        .map(
          (d) =>
            `line ${d.line} [${d.severity}] ${d.code}: ${d.message}${
              d.suggestion ? `\n  Suggested fix: ${d.suggestion}` : ""
            }`
        )
        .join("\n") || "No diagnostics.";


    // Format the HTE output.
    const hte = currentResult.hte.length
      ? currentResult.hte.join("\n")
      : "Not generated: fix the errors first.";


    // Combine all outputs into one file.
    saveFile(
      `${name}_outputs.txt`,
      `SYMTAB\n${sym}\n\nLISTING\n${listing}\n\nOBJECT CODE\n${objs}\n\nDIAGNOSTICS\n${diag}\n\nHTE PROGRAM\n${hte}\n`,
      ".txt"
    );
  };


  /*  Program Stats  */
  // Extract program information and assembly statistics.
  const p = currentResult?.program;
  const st = currentResult?.stats;

  const errs = st?.errors || 0;


  /*12. APPLICATION USER INTERFACE */
  return (
    <div className="app">

      {/* Header  */}

      <header>
        <h1>R-SIC</h1>

        <span className="sub">
          {mode === "xe"
            ? "SIC/XE, two-pass assembler"
            : "standard SIC, two-pass assembler"}
        </span>

        {/* Backend connection indicator */}
        <span
          className={`dot ${
            online === null
              ? ""
              : online
                ? "on"
                : "off"
          }`}
          title={online ? "Backend connected" : "Backend offline"}
        />

        <div className="spacer" />


        {/* Assembler mode: standard SIC or SIC/XE */}
        <div className="mode-switch" role="group" aria-label="Assembler mode">
          {[
            ["sic", "SIC"],
            ["xe", "SIC/XE"],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={mode === id ? "active" : ""}
              aria-pressed={mode === id}
              onClick={() => setMode(id)}
            >
              {label}
            </button>
          ))}
        </div>


        {/* Live assembly toggle */}
        <label className="toggle">
          <input
            type="checkbox"
            checked={live}
            onChange={(e) => setLive(e.target.checked)}
          />

          Live
        </label>


        {/* Theme switching */}
        <button
          className="ghost"
          onClick={() =>
            setTheme(theme === "dark" ? "light" : "dark")
          }
        >
          {theme === "dark" ? "Light" : "Dark"} theme
        </button>


        {/* Manual assembly button */}
        <button
          className="primary"
          onClick={assemble}
          disabled={busy}
        >
          {busy ? "Assembling..." : "Assemble"}
        </button>
      </header>


      {/*  Error Banner  */}

      {error && (
        <div className="banner">
          {error}
        </div>
      )}


      {/*  Main Layout  */}

      <main>

        {/*LEFT SECTION: SOURCE CODE EDITOR */}

        <section className="left">

          {/* Editor toolbar */}
          <div className="toolbar">

            {/* Load predefined sample programs */}
            <select
              value=""
              onChange={(e) => {
                const s = samples.find(
                  (x) => x.id === e.target.value
                );

                if (s) {
                  updateSource(s.source);
                }
              }}
              aria-label="Load a sample program"
            >
              <option value="">Load sample...</option>

              {(mode === "xe"
                ? ["SIC/XE sample", "SIC/XE simulator demo"]
                : ["Valid test", "Diagnostic test"]
              ).map((c) => (
                <optgroup key={c} label={c}>
                  {samples
                    .filter((s) => s.category === c)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>


            {/* Open an existing assembly file */}
            <button
              className="ghost"
              onClick={() => fileRef.current.click()}
            >
              upload 
            </button>

            <input
              ref={fileRef}
              type="file"
              accept=".asm,.txt,.sic"
              hidden
              onChange={onFile}
            />


            {/* Save the current source code */}
            <button
              className="ghost"
              onClick={() =>
                saveFile("program.asm", source, ".asm")
              }
            >
              Save As
            </button>


            {/* Navigate to the Test Suite */}
            <button
              className="ghost run-tests"
              onClick={runCurrentTests}
              aria-label="Run tests"
              title="Run"
            >
              <svg
                viewBox="0 0 16 16"
                aria-hidden="true"
                focusable="false"
              >
                <path d="M4 2.5v11l9-5.5z" fill="currentColor" />
              </svg>
            </button>


            {/* Display the total source line count */}
            <span className="dim count">
              {source.split("\n").length} lines
            </span>
          </div>


          {/* Main assembly source editor */}
          <Editor
            source={source}
            setSource={updateSource}
            errorLines={errorLines}
            taRef={taRef}
          />
        </section>


        {/*  RIGHT SECTION: ASSEMBLY RESULTS */}

        <section className="right" ref={testSuiteRef}>

          {/* Program statistics */}
          {p && (
            <dl className="stats">

              <div>
                <dt>Program</dt>
                <dd>{p.name}</dd>
              </div>

              <div>
                <dt>Start</dt>
                <dd>{p.start.slice(2)}</dd>
              </div>

              <div>
                <dt>Length</dt>
                <dd>{p.length.slice(2)}</dd>
              </div>

              <div>
                <dt>Entry</dt>
                <dd>{p.entry.slice(2)}</dd>
              </div>

              <div>
                <dt>Symbols</dt>
                <dd>{st.symbols}</dd>
              </div>

              <div>
                <dt>Object bytes</dt>
                <dd>{st.object_bytes}</dd>
              </div>

              <div>
                <dt>Text records</dt>
                <dd>{st.text_records}</dd>
              </div>

              {/* Display assembly success or error count */}
              <div className={errs ? "bad" : "good"}>
                <dt>Status</dt>

                <dd>
                  {errs
                    ? `${errs} error${errs > 1 ? "s" : ""}`
                    : "Assembled"}
                </dd>
              </div>
            </dl>
          )}


          {/*  Result Navigation  */}

          <nav role="tablist">

            {/* Generate one navigation button for each result tab */}
            {TABS.map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                className={tab === t ? "on" : ""}
                onClick={() => setTab(t)}
              >
                {t}

                {/* Show diagnostic count when available */}
                {t === "Diagnostics" &&
                  currentResult &&
                  currentResult.diagnostics.length > 0 && (
                    <i>
                      {currentResult.diagnostics.length}
                    </i>
                  )}
              </button>
            ))}

            <div className="spacer" />


            {/* Export all generated outputs */}
            <button
              className="ghost small"
              disabled={!currentResult}
              onClick={exportAll}
            >
              Export outputs
            </button>
          </nav>


          {/* Result Panel */}

          <div className="panel" role="tabpanel">

            {/* Test Suite has its own component and loading logic */}
            {tab === "Test suite" ? (
              <TestSuite
                result={currentResult}
              />

            ) : !currentResult ? (

              <Empty text="Write a program, then assemble it." />

            ) : (

              <>

                {/* Assembly listing */}
                {tab === "Listing" && (
                  <Listing r={currentResult} />
                )}


                {/* Symbol Table */}
                {tab === "SYMTAB" && (
                  <SymTab r={currentResult} />
                )}


                {/* Generated object code */}
                {tab === "Object code" && (
                  <ObjectCode r={currentResult} />
                )}


                {/* HTE records */}
                {tab === "HTE" && (
                  <Hte r={currentResult} />
                )}


                {/* Pass 1 execution trace */}
                {tab === "Pass 1" && (
                  <PassTrace
                    rows={currentResult.pass1}
                    pass={1}
                  />
                )}


                {/* Pass 2 execution trace */}
                {tab === "Pass 2" && (
                  <PassTrace
                    rows={currentResult.pass2}
                    pass={2}
                  />
                )}


                {/* Assembly errors and warnings */}
                {tab === "Diagnostics" && (
                  <Diagnostics
                    r={currentResult}
                    jump={jump}
                  />
                )}


                {/* SIC instruction simulator */}
                {tab === "Simulator" && (
                  <Simulator
                    key={mode}
                    mode={mode}
                    source={source}
                    ready={currentResult.success}
                  />
                )}
              </>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
