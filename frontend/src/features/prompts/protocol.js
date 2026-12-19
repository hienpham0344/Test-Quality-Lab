const schemaTypes = new Set(['array', 'boolean', 'integer', 'null', 'number', 'object', 'string'])
const object = (value) => value !== null && typeof value === 'object' && !Array.isArray(value)
const strings = (value) => Array.isArray(value) && value.every((v) => typeof v === 'string') && new Set(value).size === value.length

function validPattern(value) {
  if (typeof value !== 'string') return false
  try {
    return Boolean(new RegExp(value))
  } catch {
    return false
  }
}

// Mirror the recursive schema positions checked by prompts/protocol.py. The server
// remains authoritative for draft-specific JSON Schema rules.
function validNode(node) {
  if (typeof node === 'boolean') return true
  if (!object(node)) return false
  return Object.entries(node).every(([key, value]) => {
    switch (key) {
      case 'type': {
        const types = Array.isArray(value) ? value : [value]
        return types.length && strings(types) && types.every((t) => schemaTypes.has(t))
      }
      case 'properties': case 'patternProperties': case '$defs': case 'definitions': case 'dependentSchemas':
        return object(value) && Object.entries(value).every(([name, schema]) =>
          (key !== 'patternProperties' || validPattern(name)) && validNode(schema))
      case 'allOf': case 'anyOf': case 'oneOf': case 'prefixItems':
        return Array.isArray(value) && value.length && value.every(validNode)
      case 'items': case 'additionalProperties': case 'unevaluatedProperties': case 'if': case 'then':
      case 'else': case 'not': case 'contains': case 'propertyNames': case 'unevaluatedItems':
        return validNode(value)
      case 'required': return strings(value)
      case 'dependentRequired': return object(value) && Object.values(value).every(strings)
      case 'enum': return Array.isArray(value) && value.length
      case 'pattern': return validPattern(value)
      case '$schema': case '$ref': case '$id': case 'description': case 'title': case 'format':
        return typeof value === 'string'
      case 'uniqueItems': case 'readOnly': case 'writeOnly': case 'deprecated':
        return typeof value === 'boolean'
      case 'maxLength': case 'minLength': case 'minItems': case 'maxItems': case 'minProperties':
      case 'maxProperties': case 'minContains': case 'maxContains':
        return Number.isInteger(value) && value >= 0
      case 'minimum': case 'maximum': case 'exclusiveMinimum': case 'exclusiveMaximum': case 'multipleOf':
        return Number.isFinite(value) && (key !== 'multipleOf' || value > 0)
      default: return true
    }
  })
}

export function validOutputSchema(schema) {
  return object(schema) && schema.type === 'object' && object(schema.properties)
    && Object.keys(schema.properties).length > 0 && validNode(schema)
    && (schema.required ?? []).every((name) => Object.hasOwn(schema.properties, name))
}

export function validSchemaVersion(value) {
  return typeof value === 'string' && value.length <= 64 && /^[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*$/.test(value)
}

export function validPromptVersion(version) {
  return version?.origin === 'USER_CUSTOM' && validSchemaVersion(version.schema_version) && validOutputSchema(version.output_schema)
}
