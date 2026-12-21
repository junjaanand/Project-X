"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, AuthTokenResponse, apiFetch, setAccessToken } from "@/core/auth/client";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "register") {
        const res = await apiFetch<AuthTokenResponse>("/api/v1/auth/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: fullName,
            email: email || null,
            phone: phone || null,
            password,
            device_name: "Web Browser",
          }),
        });
        setAccessToken(res.access_token);
        router.push("/onboarding");
      } else {
        const res = await apiFetch<AuthTokenResponse>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({
            identifier,
            password,
            device_name: "Web Browser",
          }),
        });
        setAccessToken(res.access_token);
        if (res.active_store_id) {
          router.push("/workspace");
        } else {
          router.push("/onboarding");
        }
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-md flex-col justify-center px-6 py-12">
      <Card>
        <CardHeader className="space-y-2">
          <div className="flex items-center justify-between">
            <Badge variant="outline">Project X</Badge>
            <Link href="/" className="text-xs text-muted-foreground hover:underline">
              Home
            </Link>
          </div>
          <CardTitle className="text-2xl">
            {mode === "register" ? "Create Owner Account" : "Sign in to Project X"}
          </CardTitle>
          <CardDescription>
            {mode === "register"
              ? "Sign up first, then configure your Kirana, Restaurant, or Medical store."
              : "Use your registered email or phone and password."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {mode === "register" ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="full_name">Full Name</Label>
                  <Input
                    id="full_name"
                    required
                    minLength={2}
                    placeholder="Varun Patil"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="email">Email (or provide Phone below)</Label>
                  <Input
                    id="email"
                    type="email"
                    placeholder="owner@shop.in"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="phone">Phone Number</Label>
                  <Input
                    id="phone"
                    type="tel"
                    placeholder="+919876543210"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                  />
                </div>
              </>
            ) : (
              <div className="space-y-1.5">
                <Label htmlFor="identifier">Email or Phone</Label>
                <Input
                  id="identifier"
                  required
                  placeholder="owner@shop.in or +919876543210"
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                />
              </div>
            )}

            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                required
                minLength={8}
                placeholder="At least 8 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            {error && (
              <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                {error}
              </p>
            )}

            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting
                ? "Please wait..."
                : mode === "register"
                  ? "Create Account & Continue"
                  : "Sign In"}
            </Button>
          </form>

          <p className="mt-4 text-center text-sm text-muted-foreground">
            {mode === "register" ? (
              <>
                Already have an account?{" "}
                <Link href="/login" className="font-medium text-foreground underline">
                  Sign in
                </Link>
              </>
            ) : (
              <>
                New shop owner?{" "}
                <Link href="/register" className="font-medium text-foreground underline">
                  Create account
                </Link>
              </>
            )}
          </p>
        </CardContent>
      </Card>
    </main>
  );
}
