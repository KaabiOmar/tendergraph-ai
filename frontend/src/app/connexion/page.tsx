import { Suspense } from "react";
import { LoginForm } from "@/components/auth-forms";
import { Card } from "@/components/ui";

export const metadata = { title: "Connexion" };

export default function LoginPage() {
  return (
    <div className="mx-auto max-w-md">
      <h1 className="mb-4 text-2xl font-semibold tracking-tight text-slate-900">Connexion</h1>
      <Card>
        <Suspense>
          <LoginForm />
        </Suspense>
      </Card>
    </div>
  );
}
