import { describe, expect, it } from 'vitest'
import {
  CANONICAL_FIELDS,
  suggestInitialMapping,
  validateMapping,
} from '../../src/features/datasets/column-mapping'

describe('column-mapping', () => {
  describe('CANONICAL_FIELDS', () => {
    it('defines required function_name and supported canonical fields', () => {
      const funcField = CANONICAL_FIELDS.find((f) => f.key === 'function_name')
      expect(funcField).toBeDefined()
      expect(funcField.required).toBe(true)

      const keys = CANONICAL_FIELDS.map((f) => f.key)
      expect(keys).toContain('task_id')
      expect(keys).toContain('python_source')
      expect(keys).toContain('expected_output')
      expect(keys).toContain('input_data')
    })
  })

  describe('suggestInitialMapping', () => {
    it('maps exact and alias matches correctly', () => {
      const headers = ['problem_id', 'entry_point', 'docstring', 'solution', 'target']
      const mapping = suggestInitialMapping(headers)

      expect(mapping.task_id).toBe('problem_id')
      expect(mapping.function_name).toBe('entry_point')
      expect(mapping.description).toBe('docstring')
      expect(mapping.python_source).toBe('solution')
      expect(mapping.expected_output).toBe('target')
    })

    it('leaves unmapped canonical fields as null', () => {
      const headers = ['function_name', 'difficulty']
      const mapping = suggestInitialMapping(headers)

      expect(mapping.function_name).toBe('function_name')
      expect(mapping.difficulty).toBe('difficulty')
      expect(mapping.task_id).toBeNull()
      expect(mapping.python_source).toBeNull()
    })

    it('avoids assigning the same header to multiple fields during exact pass', () => {
      const headers = ['function_name']
      const mapping = suggestInitialMapping(headers)

      expect(mapping.function_name).toBe('function_name')
      const otherMapped = Object.entries(mapping)
        .filter(([k]) => k !== 'function_name')
        .some(([, v]) => v === 'function_name')
      expect(otherMapped).toBe(false)
    })
  })

  describe('validateMapping', () => {
    const headers = ['func_name', 'code', 'expected']

    it('fails when function_name is not mapped', () => {
      const mapping = { function_name: null, python_source: 'code' }
      const res = validateMapping(mapping, headers)

      expect(res.isValid).toBe(false)
      expect(res.errors.function_name).toContain('required')
    })

    it('fails when mapped column is not in headers', () => {
      const mapping = { function_name: 'non_existent_column' }
      const res = validateMapping(mapping, headers)

      expect(res.isValid).toBe(false)
      expect(res.errors.function_name).toContain('does not exist')
    })

    it('passes when required function_name is mapped', () => {
      const mapping = {
        function_name: 'func_name',
        python_source: 'code',
        expected_output: 'expected',
      }
      const res = validateMapping(mapping, headers)

      expect(res.isValid).toBe(true)
      expect(Object.keys(res.errors)).toHaveLength(0)
    })

    it('blocks duplicate target mappings when one CSV column feeds multiple fields (M07)', () => {
      const mapping = {
        function_name: 'func_name',
        task_id: 'func_name',
      }
      const res = validateMapping(mapping, headers)

      expect(res.isValid).toBe(false)
      expect(res.duplicates).toEqual([{ column: 'func_name', fields: ['function_name', 'task_id'] }])
      expect(res.errors.duplicates).toContain('mapped to multiple fields')
      expect(res.errors.function_name).toContain('Each column can map to one field only')
      expect(res.errors.task_id).toContain('Each column can map to one field only')
    })

    it('flags optional mappings that reference unknown CSV headers', () => {
      const res = validateMapping({ function_name: 'func_name', task_id: 'missing_col' }, headers)
      expect(res.isValid).toBe(false)
      expect(res.errors.task_id).toContain('does not exist')
    })
  })
})
