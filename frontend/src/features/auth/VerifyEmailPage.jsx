import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AuthApiError, verifyEmail } from '../../lib/api';
import { AuthLayout, authButton, authLink } from '../../components/auth/AuthLayout';
import { tokenFromFragment } from '../../lib/auth-token';
export function VerifyEmailPage() {
    const started = useRef(false);
    const tokenRef = useRef(null);
    const [status, setStatus] = useState('checking');
    async function submitToken(token) {
        setStatus('checking');
        try {
            await verifyEmail(token);
            tokenRef.current = null;
            setStatus('verified');
        }
        catch (error) {
            setStatus(error instanceof AuthApiError && error.status === 400 ? 'invalid' : 'unavailable');
        }
    }
    useEffect(() => {
        if (started.current)
            return;
        started.current = true;
        const token = tokenFromFragment(window.location.hash);
        tokenRef.current = token;
        window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search);
        if (!token) {
            setStatus('invalid');
            return;
        }
        void submitToken(token);
    }, []);
    return (
      <AuthLayout title="Verify your email">
        <p role="status" className="text-sm leading-6 text-zinc-300">
          {status === 'checking' ? 'Checking your link…' : status === 'verified'
            ? 'Your email is verified. You can now sign in.'
            : status === 'unavailable' ? 'Verification is temporarily unavailable. Please try again.'
              : 'This link is invalid or has expired. Request a new verification email.'}
        </p>
        {status === 'unavailable' && (
          <button type="button" className={authButton} onClick={() => {
            if (tokenRef.current) void submitToken(tokenRef.current)
          }}>Try again</button>
        )}
        <nav aria-label="Email verification options" className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
          {status === 'invalid' && <Link className={authLink} to="/resend-verification">Resend verification</Link>}
          <Link className={authLink} to="/login">Back to sign in</Link>
        </nav>
      </AuthLayout>
    );
}
