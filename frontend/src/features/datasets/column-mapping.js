/**
 * Target canonical fields and column mapping rules matching backend contracts
 * (docs/api/contracts/datasets.md, FR-CSV-003/004/005/006).
 */

export const CANONICAL_FIELDS = [
  {
    key: 'function_name',
    label: 'Function Name',
    required: true,
    description: 'Target Python function name to evaluate. Must be a valid Python identifier.',
    example: 'evaluate_solution, square, solve',
    aliases: [
      'function_name', 'function', 'func', 'entry_point', 'method_name',
      'target_function', 'func_name', 'fn', 'functionname',
    ],
  },
  {
    key: 'task_id',
    label: 'Task ID',
    required: false,
    description: 'Unique task or test case identifier (e.g., P01, HumanEval/0).',
    example: 'TASK_01, P01, HumanEval/42',
    aliases: [
      'task_id', 'task', 'id', 'problem_id', 'case_id', 'test_id',
      'benchmark_id', 'item_id', 'taskid',
    ],
  },
  {
    key: 'python_source',
    label: 'Python Source Code',
    required: false,
    description: 'Optional embedded Python code. It is only checked statically; running it is disabled until the sandbox security review passes (FR-CSV-005).',
    example: 'def square(x):\n    return x * x',
    aliases: [
      'python_source', 'code', 'source', 'solution', 'source_code',
      'py_source', 'implementation', 'canonical_solution', 'program',
    ],
  },
  {
    key: 'expected_output',
    label: 'Expected Output',
    required: false,
    description: 'JSON-formatted expected return value for test verification.',
    example: '0, "hello", [1, 2], {"status": "ok"}',
    aliases: [
      'expected_output', 'expected', 'output', 'target', 'result',
      'ground_truth', 'answer', 'expectedoutput',
    ],
  },
  {
    key: 'input_data',
    label: 'Input Data / Arguments',
    required: false,
    description: 'JSON-formatted input arguments to pass to the function.',
    example: '[5], {"x": 2, "y": 3}',
    aliases: [
      'input_data', 'input', 'inputs', 'args', 'arguments',
      'test_input', 'params', 'parameters', 'inputdata',
    ],
  },
  {
    key: 'description',
    label: 'Description / Prompt',
    required: false,
    description: 'Specification, docstring, or prompt describing the task.',
    example: 'Return True if all numbers in list are close within threshold.',
    aliases: [
      'description', 'desc', 'prompt', 'instructions', 'docstring',
      'problem_description', 'specification', 'text',
    ],
  },
  {
    key: 'task_title',
    label: 'Task Title',
    required: false,
    description: 'Short human-readable title for the task.',
    example: 'Has Close Elements',
    aliases: [
      'task_title', 'title', 'task_name', 'name', 'headline', 'summary',
    ],
  },
  {
    key: 'difficulty',
    label: 'Difficulty',
    required: false,
    description: 'Difficulty rating or category (e.g. easy, medium, hard).',
    example: 'easy, medium, hard',
    aliases: [
      'difficulty', 'level', 'difficulty_level', 'tier', 'complexity',
    ],
  },
]

/**
 * Normalizes header string for comparison.
 */
function normalizeHeader(str) {
  return String(str || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]/g, '')
}

/**
 * Suggests an initial mapping from detected CSV headers to canonical fields.
 *
 * @param {string[]} headers CSV header list
 * @returns {Record<string, string | null>} Mapping from canonical key to CSV header name
 */
export function suggestInitialMapping(headers = []) {
  const mapping = {}
  const usedHeaders = new Set()

  for (const field of CANONICAL_FIELDS) {
    mapping[field.key] = null
    const normalizedAliases = field.aliases.map(normalizeHeader)

    // First try exact / alias match
    for (const header of headers) {
      if (usedHeaders.has(header)) continue
      const normHeader = normalizeHeader(header)
      if (normalizedAliases.includes(normHeader)) {
        mapping[field.key] = header
        usedHeaders.add(header)
        break
      }
    }
  }

  // Second pass for substring match on unmapped fields
  for (const field of CANONICAL_FIELDS) {
    if (mapping[field.key]) continue
    for (const header of headers) {
      if (usedHeaders.has(header)) continue
      const normHeader = normalizeHeader(header)
      if (normHeader && field.aliases.some((alias) => normHeader.includes(normalizeHeader(alias)))) {
        mapping[field.key] = header
        usedHeaders.add(header)
        break
      }
    }
  }

  return mapping
}

/**
 * Validates the current mapping configuration.
 *
 * A CSV header may feed at most one canonical field (M07). Duplicate targets are
 * blocking errors (mirrors the server `422 INPUT_INVALID` duplicate mapping rule).
 *
 * @param {Record<string, string | null>} mapping
 * @param {string[]} headers
 * @returns {{ isValid: boolean, errors: Record<string, string>, duplicates: Array<{ column: string, fields: string[] }>, warnings: string[] }}
 */
export function validateMapping(mapping = {}, headers = []) {
  const errors = {}
  const warnings = []

  // Check required function_name
  const funcCol = mapping.function_name
  if (!funcCol || !funcCol.trim()) {
    errors.function_name = 'Function Name is required. Please map a CSV column.'
  } else if (!headers.includes(funcCol)) {
    errors.function_name = `Mapped column "${funcCol}" does not exist in CSV headers.`
  }

  // Check unknown columns on optional fields too
  for (const [key, col] of Object.entries(mapping)) {
    if (!col || key === 'function_name' || errors[key]) continue
    if (!headers.includes(col)) errors[key] = `Mapped column "${col}" does not exist in CSV headers.`
  }

  // Duplicate assignments: two canonical fields mapped to the same CSV header
  const headerUsage = new Map()
  for (const [key, col] of Object.entries(mapping)) {
    if (!col) continue
    if (!headerUsage.has(col)) headerUsage.set(col, [])
    headerUsage.get(col).push(key)
  }

  const duplicates = []
  for (const [col, keys] of headerUsage.entries()) {
    if (keys.length < 2) continue
    duplicates.push({ column: col, fields: keys })
    const fieldLabels = keys.map((k) => CANONICAL_FIELDS.find((f) => f.key === k)?.label || k).join(' and ')
    for (const key of keys) {
      errors[key] ??= `CSV column "${col}" is already mapped to ${fieldLabels}. Each column can map to one field only.`
    }
  }
  if (duplicates.length) {
    errors.duplicates = duplicates
      .map(({ column, fields }) => `CSV column "${column}" is mapped to multiple fields: ${fields.map((k) => CANONICAL_FIELDS.find((f) => f.key === k)?.label || k).join(' and ')}.`)
      .join(' ')
  }

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    duplicates,
    warnings,
  }
}

/**
 * Built-in example CSV for a quick demonstration and tests. Not an official benchmark.
 */
export const SAMPLE_BENCHMARK_CSV = `task_id,function_name,description,expected_output,input_data,python_source,difficulty
P01,square,"Return square of x","25","[5]","def square(x):\n    return x * x",easy
P02,is_even,"Return True if n is even","true","[4]","def is_even(n):\n    return n % 2 == 0",easy
P03,has_close_elements,"Check if elements in list are closer than threshold","true","[[1.0, 2.8, 3.0, 4.0, 5.0, 2.0], 0.3]","def has_close_elements(numbers, threshold):\n    for idx, elem in enumerate(numbers):\n        for idx2, elem2 in enumerate(numbers):\n            if idx != idx2 and abs(elem - elem2) < threshold:\n                return True\n    return False",medium
`
