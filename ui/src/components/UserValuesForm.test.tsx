import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { UserValuesForm, validateUserValues } from '../components/UserValuesForm'

vi.mock('../api/endpoints', () => ({
  getMyHandle: vi.fn().mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' }),
  getCnameTarget: vi.fn().mockResolvedValue(''),
  checkHostname: vi.fn().mockResolvedValue({ fqdn: '', usable: true, reason: null }),
}))

function Wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}

describe('UserValuesForm', () => {
  const schema = {
    type: 'object',
    properties: {
      ingress: {
        type: 'object',
        properties: {
          host: {
            type: 'string',
            title: 'Domain name',
            minLength: 1,
            maxLength: 64,
          },
        },
        required: ['host'],
      },
      user: {
        type: 'object',
        properties: {
          message: {
            type: 'string',
            title: 'Message',
            maxLength: 2000,
          },
        },
      },
    },
    required: ['ingress'],
  }

  const defaults = {
    ingress: {
      host: 'default.example.com',
    },
    user: {
      message: 'Hello World',
    },
  }
  const booleanSchema = {
    type: 'object',
    properties: {
      federation: {
        type: 'object',
        properties: {
          enabled: {
            type: 'boolean',
            title: 'federation.enabled',
          },
        },
      },
    },
  }

  it('renders form when schema is provided', () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByText('App settings:')).toBeInTheDocument()
    expect(screen.getAllByText('Domain name').length).toBeGreaterThan(0)
  })

  it('prefills form with default values', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={defaults}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => {
      const inputs = document.querySelectorAll('input')
      const hostInput = Array.from(inputs).find((input) => input.value === 'default.example.com')
      expect(hostInput).toBeInTheDocument()
    })
  })

  it('calls onChange with defaults when loaded', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={defaults}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith({
        ingress: { host: 'default.example.com' },
        user: { message: 'Hello World' },
      })
    })
  })

  it('returns null when schema is null', () => {
    const onChange = vi.fn()
    const { container } = render(
      <UserValuesForm
        valuesSchemaJson={null}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    expect(container.firstChild).toBeNull()
    expect(onChange).toHaveBeenCalledWith(null)
  })

  it('returns null when schema has no properties', () => {
    const onChange = vi.fn()
    const { container } = render(
      <UserValuesForm
        valuesSchemaJson={{ type: 'object', properties: {} }}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    expect(container.firstChild).toBeNull()
  })

  it('prefills boolean defaults as booleans', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={booleanSchema}
        initialValuesJson={{ federation: { enabled: false } }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith({
        federation: { enabled: false },
      })
    })
  })

  it('updates checkbox values as booleans', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={booleanSchema}
        initialValuesJson={{ federation: { enabled: false } }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    const checkbox = screen.getByRole('checkbox')
    fireEvent.click(checkbox)

    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith({
        federation: { enabled: true },
      })
    })
  })

  it('renders HostnameField for fields with title "hostname"', () => {
    const hostnameSchema = {
      type: 'object',
      properties: {
        host: {
          type: 'string',
          title: 'hostname',
        },
      },
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={hostnameSchema}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    // HostnameField renders a "Hostname" labeled input in custom mode (no wildcard domains)
    expect(screen.getByLabelText('Hostname')).toBeInTheDocument()
    // It should NOT render a regular TextField with label "hostname"
    expect(screen.queryByLabelText('hostname')).not.toBeInTheDocument()
  })

  it('renders HostnameField case-insensitively', () => {
    const hostnameSchema = {
      type: 'object',
      properties: {
        domain: {
          type: 'string',
          title: 'Hostname',
        },
      },
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={hostnameSchema}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    // HostnameField's custom-mode input has label "Hostname"
    expect(screen.getByLabelText('Hostname')).toBeInTheDocument()
  })

  it('prefills form with schema default values', async () => {
    const schemaWithDefaults = {
      type: 'object',
      properties: {
        host: {
          type: 'string',
          title: 'hostname',
        },
        mattermost: {
          type: 'object',
          properties: {
            extraEnv: {
              type: 'object',
              properties: {
                TZ: {
                  type: 'string',
                  title: 'Timezone',
                  default: 'Europe/Amsterdam',
                },
              },
            },
          },
        },
      },
      required: ['host'],
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schemaWithDefaults}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith({
        mattermost: { extraEnv: { TZ: 'Europe/Amsterdam' } },
      })
    })
  })

  it('prefers initialValuesJson over schema default annotations', async () => {
    const schemaWithDefaults = {
      type: 'object',
      properties: {
        region: {
          type: 'string',
          title: 'Region',
          default: 'us-east-1',
        },
      },
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schemaWithDefaults}
        initialValuesJson={{ region: 'eu-west-1' }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith({ region: 'eu-west-1' })
    })
  })

  describe('"Your name" prefill', () => {
    const nameSchema = {
      type: 'object',
      properties: {
        admin: {
          type: 'object',
          properties: {
            name: { type: 'string', title: 'Your name', maxLength: 12 },
          },
        },
      },
    }

    function renderName(namePrefill: string | undefined, initialValuesJson: Record<string, unknown> | null = null) {
      const onChange = vi.fn()
      render(
        <UserValuesForm
          valuesSchemaJson={nameSchema}
          initialValuesJson={initialValuesJson}
          onChange={onChange}
          namePrefill={namePrefill}
        />,
        { wrapper: Wrapper },
      )
      return onChange
    }

    it('starts with the owner name', async () => {
      const onChange = renderName('Alice Smith')
      await waitFor(() => expect(onChange).toHaveBeenCalledWith({ admin: { name: 'Alice Smith' } }))
    })

    it('leaves a stored value alone', async () => {
      const onChange = renderName('Alice Smith', { admin: { name: 'Al' } })
      await waitFor(() => expect(onChange).toHaveBeenCalledWith({ admin: { name: 'Al' } }))
      expect(onChange).not.toHaveBeenCalledWith({ admin: { name: 'Alice Smith' } })
    })

    it('stays empty for a name the field cannot hold', async () => {
      renderName('Alice Ångström-Smith')
      await waitFor(() => expect(screen.getByLabelText('Your name')).toHaveValue(''))
    })
  })

  describe('"Username" prefill', () => {
    const usernameSchema = {
      type: 'object',
      properties: {
        admin: {
          type: 'object',
          properties: {
            username: { type: 'string', title: 'Username', minLength: 2, maxLength: 8, default: 'admin' },
          },
        },
      },
    }

    function renderUsername(usernamePrefill: string | undefined, initialValuesJson: Record<string, unknown> | null = null) {
      const onChange = vi.fn()
      render(
        <UserValuesForm
          valuesSchemaJson={usernameSchema}
          initialValuesJson={initialValuesJson}
          onChange={onChange}
          usernamePrefill={usernamePrefill}
        />,
        { wrapper: Wrapper },
      )
      return onChange
    }

    it('starts with the owner handle rather than the default', async () => {
      const onChange = renderUsername('alice')
      await waitFor(() => expect(onChange).toHaveBeenCalledWith({ admin: { username: 'alice' } }))
      expect(onChange).not.toHaveBeenCalledWith({ admin: { username: 'admin' } })
    })

    it('leaves a stored value alone', async () => {
      const onChange = renderUsername('alice', { admin: { username: 'al' } })
      await waitFor(() => expect(onChange).toHaveBeenCalledWith({ admin: { username: 'al' } }))
      expect(onChange).not.toHaveBeenCalledWith({ admin: { username: 'alice' } })
    })

    it('falls back to the default for a handle the field cannot hold', async () => {
      const onChange = renderUsername('alexandria')
      await waitFor(() => expect(onChange).toHaveBeenCalledWith({ admin: { username: 'admin' } }))
    })
  })

  it('renders regular TextField for non-hostname fields', () => {
    const regularSchema = {
      type: 'object',
      properties: {
        message: {
          type: 'string',
          title: 'Message',
        },
      },
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={regularSchema}
        initialValuesJson={null}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByLabelText('Message')).toBeInTheDocument()
  })
})

describe('server validation errors', () => {
  // The real PhotoPrism catalog schema: a chart value, a nested chart value,
  // and a top-level sensitive var -- the shape that produced the report.
  const photoprismSchema = {
    type: 'object',
    additionalProperties: false,
    properties: {
      host: {
        type: 'string',
        title: 'Hostname',
        minLength: 1,
        maxLength: 253,
      },
      admin: {
        type: 'object',
        additionalProperties: false,
        properties: {
          username: {
            type: 'string',
            title: 'Username',
            minLength: 2,
            maxLength: 64,
          },
        },
        required: ['username'],
      },
      PHOTOPRISM_ADMIN_PASSWORD: {
        type: 'string',
        title: 'Password',
        minLength: 8,
        maxLength: 72,
        'x-caelus-target': 'runtime',
        'x-caelus-sensitive': true,
      },
    },
    required: ['host', 'admin', 'PHOTOPRISM_ADMIN_PASSWORD'],
  }

  const serverError = 'vars.PHOTOPRISM_ADMIN_PASSWORD: failed constraint "minLength"'

  it('shows the constraint under the field and never the raw property path', () => {
    render(
      <UserValuesForm
        valuesSchemaJson={photoprismSchema}
        initialValuesJson={null}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        errors={[serverError]}
      />,
      { wrapper: Wrapper },
    )

    // getByText rather than getAllByText: the message is rendered once, and
    // this throws if a second copy ever comes back.
    expect(screen.getByText('Must be at least 8 characters')).toBeInTheDocument()
    expect(screen.queryByText(serverError)).not.toBeInTheDocument()
    expect(screen.queryByText(/PHOTOPRISM_ADMIN_PASSWORD/)).not.toBeInTheDocument()
  })

  it('puts a client-side error on a nested field under that field', () => {
    // The dialog validates before submitting; these are the errors it passes.
    const errors = validateUserValues(photoprismSchema, { host: 'p.example.test', admin: { username: 'd' } })
    render(
      <UserValuesForm
        valuesSchemaJson={photoprismSchema}
        initialValuesJson={null}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        errors={errors}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByText('Must be at least 2 characters')).toBeInTheDocument()
    expect(screen.queryByText(/must NOT/)).not.toBeInTheDocument()
    expect(screen.queryByText('Too short')).not.toBeInTheDocument()
  })

  it('puts a missing required object on the first field inside it', () => {
    // Only the hostname filled in: the form sends no `admin` object at all.
    const errors = validateUserValues(photoprismSchema, { host: 'p.example.test' })
    expect(errors).toEqual(['user_values_json.admin: failed constraint "required"'])
    render(
      <UserValuesForm
        valuesSchemaJson={photoprismSchema}
        initialValuesJson={null}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        errors={errors}
      />,
      { wrapper: Wrapper },
    )

    const username = screen.getByLabelText(/Username/)
    expect(username).toHaveAttribute('aria-invalid', 'true')
    // Once, beneath the field; no banner copy.
    expect(screen.getByText('Required')).toBeInTheDocument()
  })

  it('counts an untouched stored secret as filled when editing', async () => {
    const onRequiredFilledChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={photoprismSchema}
        initialValuesJson={{ host: 'p.example.test', admin: { username: 'erik' } }}
        initialVars={{ PHOTOPRISM_ADMIN_PASSWORD: { sensitive: true } }}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        onRequiredFilledChange={onRequiredFilledChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => expect(onRequiredFilledChange).toHaveBeenLastCalledWith(true))

    // Clearing it on purpose is not carrying it forward.
    fireEvent.change(screen.getByLabelText(/Password/), { target: { value: 'x' } })
    fireEvent.change(screen.getByLabelText(/Password/), { target: { value: '' } })
    await waitFor(() => expect(onRequiredFilledChange).toHaveBeenLastCalledWith(false))
  })

  it('reports the first constraint an empty value fails, not the last', () => {
    const schema = {
      type: 'object',
      properties: {
        admin: {
          type: 'object',
          properties: {
            name: { type: 'string', title: 'Your name', minLength: 2, pattern: '^[^\\u0000-\\u001f\\u007f]+$' },
          },
          required: ['name'],
        },
      },
      required: ['admin'],
    }
    const errors = validateUserValues(schema, { admin: { name: '' } })
    expect(errors).toHaveLength(2)
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={null}
        onChange={vi.fn()}
        errors={errors}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByText('Must be at least 2 characters')).toBeInTheDocument()
    expect(screen.queryByText('Not in the required format')).not.toBeInTheDocument()
  })

  it('formats an error that matches no field rather than printing it raw', () => {
    render(
      <UserValuesForm
        valuesSchemaJson={photoprismSchema}
        initialValuesJson={null}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        errors={['vars.SOMETHING_ELSE: failed constraint "minLength"']}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.queryByText(/vars\.SOMETHING_ELSE/)).not.toBeInTheDocument()
  })

  it('does not re-raise a field error in the banner when the field is edited', async () => {
    const schema = {
      type: 'object',
      additionalProperties: false,
      properties: {
        host: { type: 'string', title: 'Hostname', minLength: 1 },
        ADMIN_TOKEN: {
          type: 'string',
          title: 'Admin token',
          minLength: 8,
          maxLength: 72,
          'x-caelus-target': 'runtime',
          'x-caelus-sensitive': true,
        },
      },
      required: ['host', 'ADMIN_TOKEN'],
    }

    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={null}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        errors={['vars.ADMIN_TOKEN: failed constraint "maxLength"']}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByText('Must be at most 72 characters')).toBeInTheDocument()

    // Typing clears the field's error. The banner must not pick it up: the
    // message would reappear above the form, detached from its field.
    fireEvent.change(screen.getByLabelText(/admin token/i), { target: { value: 'x' } })

    await waitFor(() => {
      expect(screen.queryByText('Must be at most 72 characters')).not.toBeInTheDocument()
    })
    expect(screen.queryByText('Too long')).not.toBeInTheDocument()
  })

  it('shows an error naming no field in the banner', () => {
    const schema = {
      type: 'object',
      properties: { host: { type: 'string', title: 'Hostname' } },
    }

    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={null}
        onChange={vi.fn()}
        errors={['vars.SOMETHING_ELSE: failed constraint "maxLength"']}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByText('Too long')).toBeInTheDocument()
  })
})

describe('string list fields', () => {
  // The shape of the custom product's `auth` block.
  const authSchema = {
    type: 'object',
    properties: {
      auth: {
        type: 'object',
        title: 'Parent titles are not shown',
        properties: {
          enabled: { type: 'boolean', title: 'Sign in with Freepod', description: 'Visitors sign in.' },
          public: {
            type: 'array',
            title: 'Public paths',
            description: 'RE2 patterns.',
            items: { type: 'string', minLength: 1 },
          },
        },
        additionalProperties: false,
      },
    },
  }

  it('labels each leaf with its own title', () => {
    render(<UserValuesForm valuesSchemaJson={authSchema} onChange={vi.fn()} />, { wrapper: Wrapper })
    expect(screen.getByLabelText('Sign in with Freepod')).toBeInTheDocument()
    expect(screen.getByLabelText('Public paths')).toBeInTheDocument()
    expect(screen.getByText('RE2 patterns. One per line.')).toBeInTheDocument()
  })

  it('prefills a stored list one entry per line', () => {
    render(
      <UserValuesForm
        valuesSchemaJson={authSchema}
        initialValuesJson={{ auth: { enabled: true, public: ['^/$', '^/static/'] } }}
        onChange={vi.fn()}
      />,
      { wrapper: Wrapper },
    )
    expect(screen.getByLabelText('Public paths')).toHaveValue('^/$\n^/static/')
  })

  it('submits the lines as a list, dropping blank ones', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={authSchema}
        initialValuesJson={{ auth: { enabled: true } }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )
    const field = screen.getByLabelText('Public paths')
    // A trailing newline is what typing the next entry starts with; it must
    // survive rather than be swallowed by a round trip through the list.
    fireEvent.change(field, { target: { value: '^/$\n' } })
    expect(field).toHaveValue('^/$\n')
    fireEvent.change(field, { target: { value: '^/$\n\n^/static/\r\n' } })

    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ auth: { enabled: true, public: ['^/$', '^/static/'] } })
    })
  })

  it('validates the submitted list against the schema', () => {
    expect(validateUserValues(authSchema, { auth: { enabled: true, public: ['^/$'] } })).toEqual([])
    expect(validateUserValues(authSchema, { auth: { enabled: true, public: '^/$' } })).not.toEqual([])
  })
})

describe('enum fields', () => {
  const enumSchema = {
    type: 'object',
    properties: {
      auth: {
        type: 'object',
        properties: {
          enabled: { type: 'boolean', title: 'Sign in with Freepod' },
          access: { type: 'string', title: 'Who can sign in', enum: ['anyone', 'listed'] },
        },
      },
      replicas: { type: 'integer', title: 'Replicas', enum: [1, 2, 3] },
    },
    required: ['replicas'],
  }

  it('renders an enum as a dropdown of its values', async () => {
    render(<UserValuesForm valuesSchemaJson={enumSchema} onChange={vi.fn()} />, { wrapper: Wrapper })
    const select = screen.getByRole('combobox', { name: 'Who can sign in' })
    expect(screen.queryByRole('textbox', { name: 'Who can sign in' })).not.toBeInTheDocument()
    fireEvent.mouseDown(select)
    const options = (await screen.findAllByRole('option')).map((o) => o.textContent)
    expect(options).toEqual(['Not set', 'anyone', 'listed'])
  })

  it('offers no empty option for a required enum', async () => {
    render(<UserValuesForm valuesSchemaJson={enumSchema} onChange={vi.fn()} />, { wrapper: Wrapper })
    fireEvent.mouseDown(screen.getByRole('combobox', { name: /Replicas/ }))
    const options = (await screen.findAllByRole('option')).map((o) => o.textContent)
    expect(options).toEqual(['1', '2', '3'])
  })

  it('prefills the stored value and submits a selection with its schema type', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={enumSchema}
        initialValuesJson={{ auth: { enabled: true, access: 'anyone' }, replicas: 1 }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )
    expect(screen.getByRole('combobox', { name: 'Who can sign in' })).toHaveTextContent('anyone')

    fireEvent.mouseDown(screen.getByRole('combobox', { name: 'Who can sign in' }))
    fireEvent.click(await screen.findByRole('option', { name: 'listed' }))
    fireEvent.mouseDown(screen.getByRole('combobox', { name: /Replicas/ }))
    fireEvent.click(await screen.findByRole('option', { name: '3' }))

    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ auth: { enabled: true, access: 'listed' }, replicas: 3 })
    })
  })

  it('drops the value when set back to Not set', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={enumSchema}
        initialValuesJson={{ auth: { enabled: true, access: 'listed' }, replicas: 2 }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )
    fireEvent.mouseDown(screen.getByRole('combobox', { name: 'Who can sign in' }))
    fireEvent.click(await screen.findByRole('option', { name: 'Not set' }))

    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ auth: { enabled: true }, replicas: 2 })
    })
  })
})

describe('conditionals inside an object', () => {
  // The shape of the custom product's `auth` block.
  const schema = {
    type: 'object',
    properties: {
      auth: {
        type: 'object',
        properties: {
          enabled: { type: 'boolean', title: 'Sign in with Freepod' },
          access: { type: 'string', title: 'Who can sign in', enum: ['anyone', 'listed'] },
          public: { type: 'array', title: 'Public paths', items: { type: 'string' } },
        },
        if: { properties: { enabled: { const: true } }, required: ['enabled'] },
        then: { properties: { access: {}, public: {} } },
        additionalProperties: false,
      },
    },
  }

  it('shows the sign-in settings only while sign-in is checked', async () => {
    render(<UserValuesForm valuesSchemaJson={schema} onChange={vi.fn()} />, { wrapper: Wrapper })
    expect(screen.queryByLabelText('Public paths')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Who can sign in' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Sign in with Freepod'))
    expect(await screen.findByLabelText('Public paths')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Who can sign in' })).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Sign in with Freepod'))
    await waitFor(() => expect(screen.queryByLabelText('Public paths')).not.toBeInTheDocument())
  })

  it('does not submit the hidden settings once sign-in is unchecked', async () => {
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={{ auth: { enabled: true, access: 'listed', public: ['^/$'] } }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )
    expect(await screen.findByLabelText('Public paths')).toHaveValue('^/$')
    fireEvent.click(screen.getByLabelText('Sign in with Freepod'))

    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ auth: { enabled: false } })
    })
  })
})

describe('UserValuesForm conditionals', () => {
  const nextcloudSchema = {
    $schema: 'https://json-schema.org/draft/2020-12/schema',
    type: 'object',
    additionalProperties: false,
    properties: {
      host: { type: 'string', title: 'Host' },
      auth: {
        type: 'object',
        properties: {
          enabled: { type: 'boolean', title: 'Sign in with Freepod', default: true },
        },
      },
      NEXTCLOUD_ADMIN_PASSWORD: {
        type: 'string',
        title: 'Admin password',
        'x-caelus-target': 'runtime',
        'x-caelus-sensitive': true,
      },
    },
    required: ['host'],
    if: {
      required: ['auth'],
      properties: {
        auth: { required: ['enabled'], properties: { enabled: { const: false } } },
      },
    },
    then: { required: ['NEXTCLOUD_ADMIN_PASSWORD'] },
  }

  const password = () => screen.queryByLabelText(/admin password/i)
  const signIn = () => screen.getByRole('checkbox', { name: /sign in with freepod/i })

  it('shows the password only while sign-in is off, and requires it then', async () => {
    render(
      <UserValuesForm valuesSchemaJson={nextcloudSchema} onChange={vi.fn()} onVarsChange={vi.fn()} />,
      { wrapper: Wrapper },
    )

    expect(signIn()).toBeChecked()
    expect(password()).not.toBeInTheDocument()

    fireEvent.click(signIn())
    await waitFor(() => expect(password()).toBeInTheDocument())
    expect(password()).toBeRequired()

    fireEvent.click(signIn())
    await waitFor(() => expect(password()).not.toBeInTheDocument())
  })

  it('reports required fields filled only once a shown conditional field holds a value', async () => {
    const onRequiredFilledChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={nextcloudSchema}
        initialValuesJson={{ host: 'cloud.example.test' }}
        onChange={vi.fn()}
        onVarsChange={vi.fn()}
        onRequiredFilledChange={onRequiredFilledChange}
      />,
      { wrapper: Wrapper },
    )

    await waitFor(() => expect(onRequiredFilledChange).toHaveBeenLastCalledWith(true))
    fireEvent.click(signIn())
    await waitFor(() => expect(onRequiredFilledChange).toHaveBeenLastCalledWith(false))
    fireEvent.change(password()!, { target: { value: 'correct-horse' } })
    await waitFor(() => expect(onRequiredFilledChange).toHaveBeenLastCalledWith(true))
  })

  it('never submits a hidden field, not even what was typed before it was hidden', async () => {
    const onChange = vi.fn()
    const onVarsChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={nextcloudSchema}
        initialValuesJson={{ host: 'cloud.example.test' }}
        onChange={onChange}
        onVarsChange={onVarsChange}
      />,
      { wrapper: Wrapper },
    )

    fireEvent.click(signIn())
    await waitFor(() => expect(password()).toBeInTheDocument())
    fireEvent.change(password()!, { target: { value: 'correct-horse' } })
    await waitFor(() =>
      expect(onVarsChange).toHaveBeenLastCalledWith({
        NEXTCLOUD_ADMIN_PASSWORD: { value: 'correct-horse' },
      }),
    )

    fireEvent.click(signIn())
    await waitFor(() => expect(onVarsChange).toHaveBeenLastCalledWith({}))
    // Back at the default it was never set to, so nothing is sent for it.
    expect(onChange).toHaveBeenLastCalledWith({ host: 'cloud.example.test' })

    // The typed value is kept, and comes back with the field.
    fireEvent.click(signIn())
    await waitFor(() =>
      expect(onVarsChange).toHaveBeenLastCalledWith({
        NEXTCLOUD_ADMIN_PASSWORD: { value: 'correct-horse' },
      }),
    )
  })

  it('hides a chart value its branch mentions, and drops it from the submission', async () => {
    const schema = {
      type: 'object',
      properties: {
        mode: { type: 'string', title: 'Mode' },
        smtp: { type: 'object', properties: { host: { type: 'string', title: 'SMTP host' } } },
      },
      if: { required: ['mode'], properties: { mode: { const: 'mail' } } },
      then: { required: ['smtp'] },
    }
    const onChange = vi.fn()
    render(
      <UserValuesForm
        valuesSchemaJson={schema}
        initialValuesJson={{ mode: 'mail', smtp: { host: 'mx.example.test' } }}
        onChange={onChange}
      />,
      { wrapper: Wrapper },
    )

    expect(screen.getByLabelText('SMTP host')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Mode'), { target: { value: 'none' } })
    await waitFor(() => expect(screen.queryByLabelText('SMTP host')).not.toBeInTheDocument())
    expect(onChange).toHaveBeenLastCalledWith({ mode: 'none' })
  })
})

describe('UserValuesForm immutable fields', () => {
  const schema = {
    type: 'object',
    properties: {
      image: { type: 'string', title: 'Image' },
      auth: {
        type: 'object',
        title: 'Sign-in',
        properties: {
          enabled: {
            type: 'boolean',
            title: 'Sign in with Freepod',
            default: true,
            'x-caelus-immutable': true,
          },
          access: { type: 'string', title: 'Access' },
        },
      },
    },
  }
  const NOTE = /Sign in with Freepod was chosen when this app was deployed and cannot be changed/

  const renderForm = (props: Partial<Parameters<typeof UserValuesForm>[0]> = {}) => {
    const onChange = vi.fn()
    render(
      <UserValuesForm valuesSchemaJson={schema} onChange={onChange} {...props} />,
      { wrapper: Wrapper },
    )
    return onChange
  }

  it('locks a held value with the note and submits it as stored', async () => {
    const onChange = renderForm({ initialValuesJson: { image: 'a', auth: { enabled: false } } })

    const checkbox = screen.getByRole('checkbox', { name: 'Sign in with Freepod' })
    expect(checkbox).not.toBeChecked()
    expect(checkbox).toBeDisabled()
    fireEvent.mouseOver(screen.getByTitle(NOTE))
    expect(await screen.findByRole('tooltip')).toHaveTextContent(NOTE)

    fireEvent.change(screen.getByLabelText('Image'), { target: { value: 'b' } })
    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ image: 'b', auth: { enabled: false } })
    })
  })

  it('offers a value the deployment does not hold, filled from the default', () => {
    renderForm({ initialValuesJson: { image: 'a' } })
    const checkbox = screen.getByRole('checkbox', { name: 'Sign in with Freepod' })
    expect(checkbox).toBeChecked()
    expect(checkbox).toBeEnabled()
    expect(screen.queryByTitle(NOTE)).not.toBeInTheDocument()
  })

  it('offers the field when deploying', async () => {
    const onChange = renderForm({ initialValuesJson: null })
    const checkbox = screen.getByRole('checkbox', { name: 'Sign in with Freepod' })
    expect(checkbox).toBeEnabled()
    expect(screen.queryByTitle(NOTE)).not.toBeInTheDocument()
    fireEvent.click(checkbox)
    await waitFor(() => {
      expect(onChange).toHaveBeenLastCalledWith({ auth: { enabled: false } })
    })
  })

  it('submits a held value while a conditional hides its field', async () => {
    const onChange = renderForm({
      valuesSchemaJson: {
        ...schema,
        if: { required: ['image'], properties: { image: { const: 'a' } } },
        then: { required: ['auth'] },
      },
      initialValuesJson: { image: 'a', auth: { enabled: false } },
    })

    fireEvent.change(screen.getByLabelText('Image'), { target: { value: 'hidden' } })
    await waitFor(() => {
      expect(screen.queryByRole('checkbox', { name: 'Sign in with Freepod' })).not.toBeInTheDocument()
    })
    expect(onChange).toHaveBeenLastCalledWith({ image: 'hidden', auth: { enabled: false } })
  })

  it('shows only the immutable note on a managed key holding nothing else', () => {
    const onlyEnabled = {
      type: 'object',
      properties: {
        auth: { type: 'object', title: 'Sign-in', properties: { enabled: schema.properties.auth.properties.enabled } },
      },
    }
    renderForm({
      valuesSchemaJson: onlyEnabled,
      initialValuesJson: { auth: { enabled: false } },
      managedKeys: ['auth'],
      onTakeOver: vi.fn(),
    })
    expect(screen.getByTitle(NOTE)).toBeInTheDocument()
    expect(screen.queryByText(/is managed by/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Take over' })).not.toBeInTheDocument()
  })

  it('keeps Take over for the rest of a managed key, and the held field locked', () => {
    renderForm({
      initialValuesJson: { auth: { enabled: false, access: 'listed' } },
      managedKeys: ['auth'],
      onTakeOver: vi.fn(),
    })
    expect(screen.getByTitle(NOTE)).toBeInTheDocument()
    expect(screen.getByText(/Sign-in is managed by/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Take over' })).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Sign in with Freepod' })).toBeDisabled()
  })

  it('keeps a held field locked once its key is taken over', () => {
    renderForm({
      initialValuesJson: { auth: { enabled: false, access: 'listed' } },
      managedKeys: [],
    })
    expect(screen.getByRole('checkbox', { name: 'Sign in with Freepod' })).toBeDisabled()
    expect(screen.getByLabelText('Access')).not.toHaveAttribute('readonly')
  })
})
